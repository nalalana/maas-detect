"""Integration and accuracy checks use original signed responses only, never paid generations."""
import sys,math,os,subprocess,zipfile,json
from collections import Counter
import pytest,requests
from scipy.stats import hypergeom
from core import HOME,RESULTS,read,canonical,identity
import vault,openfinger as fp,recheck as rc,livecheck
import rare_signals as sparse

@pytest.fixture(scope='module')
def evidence(runs):
    return runs,rc.survey(runs)

def test_archived_requests_and_responses(evidence):
    runs,v=evidence
    n=v['totals']
    assert n['calls']==n['requests']==n['responses']+n['failed']
    assert n['responses']>=n['usage']>=0 and n['responses']>=n['empty']>=0
    assert v['signed']==len(runs) and 0<=n['probabilities']<=n['responses']
    assert v['unique_responses']+n.get('missing_id',0)+n['duplicate_id']==n['responses']
    assert all(r.id==r.meta['id'] for r in runs.values())
    assert n['calls']>=v['unique_requests']>=v['available']>=0

def test_backup_restore_and_separation(evidence,monkeypatch,tmp_path):
    monkeypatch.setattr(vault,'BACKUPS',tmp_path)
    runs,v=evidence
    out=vault.backup(runs)
    assert out['verified']==v['totals']['calls']
    p=vault.backup_path(runs)
    before=p.stat().st_mtime_ns
    assert vault.backup(runs)==out and p.stat().st_mtime_ns==before
    with zipfile.ZipFile(p) as z:
        assert all(name.split('/')[-1] in vault.FILES for name in z.namelist())
        assert z.testzip() is None

def test_archive_standalone_replay(evidence,monkeypatch,tmp_path):
    monkeypatch.setattr(vault,'BACKUPS',tmp_path)
    runs,v=evidence
    f=vault.backup_path(runs)
    if not f.exists():vault.backup(runs)
    with vault.archived(f,identity()[1]) as restored:
        assert all(x.path.parent!=RESULTS for x in restored.values())
        paths=[x.path for x in restored.values()]
        assert canonical(rc.survey(restored))==canonical(rc.survey(runs))
    assert not any(x.exists() for x in paths)

def test_recovery_needs_no_outgoing_connection():
    # Python audit events prohibit socket activity for the entire recovery process.
    script="""import sys
def offline(event,args):
    if event.startswith('socket.'):raise AssertionError(event)
sys.addaudithook(offline)
import vault,recheck,livecheck
x=vault.verified()
assert recheck.survey(x)['signed']==len(x)
"""
    result=subprocess.run([sys.executable,'-B','-c',script],cwd=HOME,capture_output=True,timeout=120)
    assert result.returncode==0,result.stderr.decode(errors='replace')[-500:]

def test_matching_uses_whole_request(evidence):
    runs,_=evidence
    full_id=next((rid for rid,run in runs.items() if run.rows),None)
    if not full_id:pytest.skip('No calls in signed runs')
    r=runs[full_id].rows[0]
    group=vault.match(runs,full_id,1)
    assert any(t['id']==full_id and t['seq']==1 for t in group)
    for hit in group:
        other=runs[hit['id']].rows[hit['seq']-1]
        assert other['request']==r['request']
        k=other['task']['role']
        assert runs[hit['id']].meta['channels'][k]['url']==runs[full_id].meta['channels'][r['task']['role']]['url']
    with pytest.raises(ValueError):vault.match(runs,full_id,0)

def test_held_out_reference_and_lookup_do_not_leak(evidence,full_id,ref_id):
    runs,z=evidence
    bulk=runs[full_id]
    pure=rc.control_groups(bulk)
    assert len(pure)==17
    rows=rc.group_by(bulk.rows,'block')
    for code,(role,samples) in pure.items():
        ref=rc.reference(runs[ref_id],bulk,pure,code)
        assert not rc.unique_ids(samples)&ref['ids']
        ev=[rc.extract(r) for r in samples]
        d1=fp.window(ev,ref['a'],ref['b'])
        d2=fp.window(ev,ref['a'],ref['b'],ref['others'])
        assert [v['pred'] for v in d1['items']]==[v['pred'] for v in d2['items']]
        with pytest.raises(ValueError):rc.classify(rows[code],rc.reference(runs[ref_id],bulk,pure))
    assert all(x['task']['role'] in ('A','B') for x in runs[ref_id].rows)

def test_open_set_outcomes_by_request(evidence):
    runs,z=evidence
    if not z['experiments']:pytest.skip('Requires a full trial')
    d={x['id']:x for x in z['experiments']}
    for rid,run in d.items():
        seqs=[s for b in run['blocks'] for s in b['seqs']]
        assert sorted(seqs)==list(range(1,len(runs[rid].rows)+1))
        for g in run['blocks']:
            assert g['n']==len(g['items'])==len(g['seqs'])
            assert g['usable']==g['a']+g['b']+g['u']
            if g['similar']:assert g['uq']>=2
            if g['candidate']=='cross':assert g['bq']>=2

def test_adjusted_rare_signal_thresholds(evidence,full_id):
    _,z=evidence
    bulk=next(t for t in z['experiments'] if t['id']==full_id)
    tested=[g['rates'] for g in bulk['strata'] if 'rates' in g]
    assert tested
    for rates in tested:
        for mode in ('text','prob'):
            g=rates[mode]
            assert 0<=g['hits']<=g['n'] and 0<=g['baseline']<=g['control']
            if g['p'] is None:
                assert not g['supported'] and g['adjusted'] is None
            else:
                assert g['adjusted']==pytest.approx(min(1,g['p']*len(tested)))
                assert g['supported']==(g['adjusted']<=.05)

def test_exact_tail(evidence,full_id,ref_id):
    runs,_=evidence
    train=runs[ref_id]
    a,b=[fp.bank_for(rc.extract(r) for r in train.rows if r['task']['role']==k) for k in 'AB']
    groups=rc.control_groups(runs[full_id])
    controls=[r for role,g in groups.values() if role=='A' for r in g]
    def tally(rows,q):
        z=[fp.assign(rc.extract(x),a,b)['pred'] for x in rows if rc.qid(x)==q]
        return z.count('B'),len(z)-z.count('?')
    for q in runs[full_id].meta['bank']['selected']:
        j,m=tally(controls,q)
        k,n=tally(runs[full_id].rows,q)
        # Check the arithmetic on observed margins, without manufacturing any answers.
        k,n=k-j,n-m
        p=sparse.upper({q:(k,n)},{q:(j,m)})['p']
        if n<18 or m<20:assert p is None
        else:assert p==pytest.approx(hypergeom.sf(k-1,n+m,k+j,n))

def test_analytic_exposure():
    v=fp.coverage(.01,100)
    assert v['one']==pytest.approx(1-.99**100) and v['n95']==299
    assert v['cross']==pytest.approx(1-.99**100-5*(.99**80-.99**100))

def test_native_black_box_does_not_require_probability_fields(evidence,sources):
    if not sources.plain:pytest.skip('Requires a tier fingerprint run')
    runs,z=evidence
    ref=rc.native_reference(runs[sources.plain])
    tests=[x for x in z['native']['groups'] if x['id'] in (*sources.standard,*sources.tier)]
    assert len(tests)==3*(len(sources.standard)+len(sources.tier))-2
    used=set()
    for x in tests:
        records=[runs[x['id']].rows[i-1] for i in x['seqs']]
        ids=rc.unique_ids(records)
        assert not (ids&used or ids&ref['ids'])
        used|=ids
        assert all('logprobs' not in r['request'] and 'top_logprobs' not in r['request'] for r in records)
        obs=[rc.extract(r) for r in records]
        assert all(o.intervals is None for o in obs)
        assert fp.text_window(obs,*ref['refs'])['verdict']==x['verdict']
        assert fp.window(obs,{}, {})['candidate']=='insufficient'
        if x['similar']:assert x['verdict']=='outside'
    with pytest.raises(ValueError):
        rc.native_group(ref,runs[sources.plain],'A',rc.group_by(runs[sources.plain].rows,'role')['A'])

def test_real_collection_plans_are_offline(full_id,sources):
    if not sources.plain:pytest.skip('Requires a tier fingerprint run')
    before=vault.stamp()
    for kind,n in (('lottery',300),('watch',20),('plain',72)):
        plan,ts,p=livecheck.public_plan(kind,n,.01)
        assert plan['cost']==0 and 0<plan['upper']<.20
        assert len(ts)==n and len(set(t['case'] for t in ts))==plan['questions']
        assert all(('logprobs' in t['params'])==(kind!='plain') for t in ts)
        assert all('block' not in t and t['role']=='T' for t in ts)
    with pytest.raises(ValueError):livecheck.public_plan('plain',20)
    assert before==vault.stamp()

def test_reuse_browser_endpoints(evidence,base_url,sources):
    full_id=next((rid for rid,run in evidence[0].items() if run.rows),None)
    if not full_id:pytest.skip("No archived calls")
    runs,v=evidence
    with requests.Session() as s:
        s.trust_env=False
        base=base_url
        page=s.get(base+'/',timeout=5)
        assert '/reuse.js' in page.text and s.get(base+'/reuse.js',timeout=6).ok
        stored=s.get(base+'/api/reuse',timeout=30).json()
        assert stored['totals']==v['totals'] and stored['manifest']==v['manifest']
        m=s.get(base+'/api/matches',params=dict(id=full_id,seq=1),timeout=8)
        assert m.json()==vault.match(runs,full_id,1)
        token=s.get(base+'/api/snapshot',timeout=30).json()['csrf']
        h={'Origin':base,'X-Lab':token}
        assert s.post(base+'/api/recompute',json={},headers=h,timeout=35).json()['manifest']==v['manifest']
        if sources.plain:assert s.post(base+'/api/planlive',json=dict(plan='plain',n=72),headers=h,timeout=20).json()['cost']==0
        assert s.post(base+'/api/recompute',json={},timeout=5).status_code==403
