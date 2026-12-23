"""Offline checks on unmodified, signed API responses. No paid calls or generated answers."""
from collections import Counter
from dataclasses import fields
import math
import pytest
import requests
from core import RESULTS,digest,read,verify,identity,entries
from lab import folder,replay
from analysis import complete,anomalies
from historical import reference_regression
from evaluation import evaluate_path,grouped_predictions
from trial import calibration,observation,signature,rules_hash,DESIGN
from server import load
import blind

def records(p):
    verify(p,identity()[1])
    return [x['record'] for x in entries(p)]

def finished(plan):
    return [p for p in sorted(RESULTS.glob('2*')) if (p/'seal.json').is_file()
            and read(p/'meta.json')['plan']==plan and read(p/'state.json')['status']=='finished']

def test_historical_open_set():
    review=reference_regression()
    if not review:pytest.skip('Requires two default fingerprint runs and one tier run')
    assert len(review)==6
    known=[x for x in review if not x['other']]
    novel=[x for x in review if x['other']]
    assert len(known)==4 and len(novel)==2
    assert all(0<=x['original_alpha']<=1 and x['questions']>0 for x in review)
    for p in finished('fingerprint'):
        fp=load(p)['fingerprint']
        if fp and (not fp['independent'] or fp['coverage']['status']!='compatible'):
            assert fp['alpha'] is None and fp['interval'] is None

def test_reference_is_blind_and_reproducible(ref_id):
    p=folder(ref_id)
    rows=records(p)
    assert len(rows)==144 and set(x['task']['role'] for x in rows)=={'A','B'}
    assert {f.name for f in fields(blind.Observation)}=={'question','vector','answer'}
    bank=calibration(ref_id)
    assert len(bank['items'])==12 and len(bank['selected'])==5
    inputs=[(x['task']['role'],observation(x)) for x in rows if x['ok']]
    refit=blind.train(inputs[::-1])
    assert all(bank[k]==v for k,v in refit.items())
    assert all(signature(x)==bank['hashes'][x['task']['case']] for x in rows)
    for q in bank['selected']:
        item=bank['items'][q]
        assert item['quality']>=1.4 and item['gap']>=3
        assert all(5<=item[k]['n']<=6 for k in 'AB')

def test_missing_probabilities_remain_unscored(ref_id):
    bank=calibration(ref_id)
    seen=0
    for p in finished('fingerprint'):
        for r in records(p):
            if r['task']['case'] in bank['selected'] and r['ok'] and not r['response']['choices'][0].get('logprobs'):
                obs=observation(r)
                assert obs.vector is None and blind.decide(bank,obs)['pred']=='?'
                seen+=1
    if not seen:pytest.skip('Requires responses without logprobs')

def test_reasoning_denominators_are_paired():
    candidates=finished('reason')+finished('all')+finished('capacity')
    if not candidates:pytest.skip('Requires a completed reasoning test')
    p=candidates[-1]
    rs=[r for r in records(p) if r['task']['kind']=='reason']
    limited=[r for r in rs if not complete(r)]
    assert all('未通过' not in anomalies(r) for r in limited)
    d=load(p)
    a=next(x for x in d['comparisons'] if x['kind']=='reason')
    if not a['wins']+a['loss']:assert a['p'] is None
    assert len(rs)==2*(a['wins']+a['loss']+a['ties'])+a['dropped']

@pytest.fixture(scope='module')
def sealed_trial(full_id):
    p=folder(full_id)
    assert (p/'seal.json').exists(), '盲测仍在采集，尚未封存'
    return read(p/'meta.json'),records(p),evaluate_path(p)

def test_prespecified_assignments_and_signatures(sealed_trial,ref_id):
    meta,rows,v=sealed_trial
    bank=calibration(ref_id)
    assert meta['bank_hash']==digest(bank) and meta['rules_hash']==rules_hash()
    assert meta['reference']==ref_id and meta['design']==list(map(list,DESIGN))
    assert len(rows)==sum(n*k for n,b,c,k in DESIGN)==1160
    assert len(v['blocks'])==sum(k for n,b,c,k in DESIGN)==42
    assert sum(map(lambda g:len(g['seqs']),v['blocks']))==len(rows)
    assert sorted(i for g in v['blocks'] for i in g['seqs'])==list(range(1,len(rows)+1))
    ref_ids={r['response']['id'] for r in records(folder(ref_id)) if r['ok']}
    assert not ref_ids.intersection(r['response']['id'] for r in rows if r['ok'])
    assert all(r['task']['case'] in bank['selected'] for r in rows)
    assert all(r['score']==blind.decide(bank,observation(r)) for r in rows if r['ok'])
    rev=grouped_predictions(rows[::-1])
    assert all(all(b[k]==val for k,val in rev[b['code']].items()) for b in v['blocks'])

def test_all_denominators_and_matched_hits(sealed_trial):
    meta,rows,v=sealed_trial
    assert v['used']==sum(r['score'].get('pred','?')!='?' for r in rows)
    for role,m in v['matrix'].items():
        by_role=[x for x in rows if x['task']['role']==role]
        assert sum(m.values())==len(by_role)
        assert Counter(x['score'].get('pred','?') for x in by_role)==Counter(m)
    verified_ab=sum(v['matrix'][k][pred] for k in 'AB' for pred in 'ABU')
    for method in ('pred','letter'):
        a=v['compare'][method]
        assert a['n']==a['hits']+a['rejected']+a['errors']==verified_ab
    c=v['changes']
    assert c['gain']==c['ties_resolved']+c['errors_fixed']
    assert c['gain']-c['loss']==v['compare']['pred']['hits']-v['compare']['letter']['hits']
    assert c['both']+c['gain']+c['loss']+c['neither']==verified_ab
    for s in v['strata']:
        assert s['strong']<=s['screen']<=s['k']
        assert s['supported']<=min(s['strong'],s['possible'],s['matched_screen'])
        if s['b']<2:assert not s['possible'] and not s['supported']
        assert s['screen']+s['quiet']+s['unknown']+s['review']+s['insufficient']==s['k']
        for k in ('strong','screen','unknown'):
            lo,hi=s[k+'_ci']
            assert lo-1e-12<=s[k]/s['k']<=hi+1e-12
    assert sum(s['scored'] for s in v['strata'])==v['used']
    assert sum(q['c'] for q in v['question_stats'])==sum(v['matrix']['C'].values())

def test_output_meter_on_signed_samples():
    files=finished('echo')
    if not files:pytest.skip('Requires an echo run')
    for p in files:
        responses=records(p)
        assert {r['task']['size'] for r in responses}=={2,4,8,16,32,64,128,256}
        rows={r['seq']:r for r in responses}
        for g in load(p)['output_fit']:
            pts=g['points']
            assert len(pts)+g['excluded']==sum(r['task']['role']==g['role'] for r in responses)
            for x in pts:
                r=rows[x['seq']]
                assert r['finish']=='stop' and r['answer'].strip()
                assert x['adjusted']==r['reported_out']-(r['reasoning'] or 0)
                assert x['adjusted']-x['observed']==x['offset']==r['visible_delta']
            if g['fit']:
                f=g['fit']
                assert len(pts)>=6 and f['lo']<=f['a']<=f['hi']
                assert math.isclose(sum(x['observed']*f['a']+f['b'] for x in pts),sum(x['adjusted'] for x in pts))
                assert max(abs(x['adjusted']-f['a']*x['observed']-f['b']) for x in pts)<=f['max_residual']+1e-8

def test_live_monitor_has_no_route_labels():
    paths=finished('monitor')
    if not paths:pytest.skip('Requires a monitor run')
    for p in paths:
        rows=records(p)
        assert all(x['task']['role']=='T' for x in rows)
        z=evaluate_path(p)
        assert len(z['blocks'])==1 and 'matrix' not in z
        assert z['blocks'][0]['n']==len(rows)
        assert sorted(z['blocks'][0]['seqs'])==list(range(1,len(rows)+1))

def test_new_pages_show_only_verified_results(sealed_trial,full_id,base_url):
    _,rows,v=sealed_trial
    base=base_url
    with requests.Session() as s:
        s.trust_env=False
        assert '/research.js' in s.get(base+'/',timeout=8).text
        assert 'experimentView' in s.get(base+'/research.js',timeout=8).text
        d=s.get(base+'/api/snapshot',timeout=35).json()
        r=next(x for x in d['runs'] if x['meta']['id']==full_id)
        assert r['verified'] and r['evaluation']==v
        x=next((x for x in rows if x['task']['role']=='C' and x['ok']),None)
        if not x:pytest.skip('Requires responses from held-out role C')
        e=s.get(base+'/api/event',params={'id':full_id,'seq':x['seq']},timeout=8).json()['record']
        assert e['response']['logprobs']==x['response']['choices'][0]['logprobs']
        ts=replay(folder(full_id),{},seq=x['seq'],expand=False)
        assert len(ts)==1 and ts[0]['role']=='C' and ts[0]['params']==x['task']['params']



def test_locked_joint_study_against_new_replies(sealed_trial,full_id):
    from screening import code_hash,CHALLENGE
    from scipy.stats import fisher_exact
    base,before,first=sealed_trial
    paths=[p for p in finished('blind') if
           (read(p/'meta.json').get('secondary') or {}).get('control')==full_id]
    if not paths:pytest.skip('Requires a challenge linked to the full trial')
    p=paths[-1]
    current=records(p)
    m=read(p/'meta.json')
    now=evaluate_path(p)
    assert m['secondary']['rules']==code_hash()
    assert m['secondary']['control']==full_id
    assert m['secondary']['head']==read(folder(full_id)/'seal.json')['seal']['head']
    assert m['bank_hash']==base['bank_hash']
    assert m['design']==list(map(list,CHALLENGE))
    assert not {x['response']['id'] for x in current if x['ok']}.intersection(
        x['response']['id'] for x in before if x['ok'])
    assert min(x['started'] for x in current)>max(x['ended'] for x in before)
    assert first['secondary']['kind']=='retrospective' and now['secondary']['kind']=='prospective'
    for d in (first,now):
        for v,b in zip(d['secondary']['tests'],d['blocks']):
            assert v['code']==b['code'] and v['b']==b['b']
            if b['missing']<=b['n']*.1:assert (v['status']=='strong')==(b['b_questions']>=2)
            for metric in v['metrics']:
                k,n=metric['novel'],metric['n']
                ps=[fisher_exact([[k,n-k],[x,mass-x]],alternative='greater').pvalue
                    for x,mass in (metric['A'],metric['B'])]
                assert metric['adjusted']==pytest.approx(min(1,max(ps)*len(base['bank']['selected'])))
                if d is first and not b['true_c'] and b['true_b'] in (0,b['n']):
                    # A pure control group never contributes to its own background counts.
                    role='B' if b['true_b'] else 'A'
                    expected=(100 if b['true_b'] else 300)-b['n']
                    assert metric[role][1]==expected//len(base['bank']['selected'])
    assert sum(map(len,(g['seqs'] for g in now['blocks'])))==len(current)
