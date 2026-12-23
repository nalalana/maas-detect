"""Offline verification on genuine signed runs. Never sends a request to a model."""
from collections import defaultdict
import csv, io, json, re, zipfile
import pytest
import requests
from core import (RESULTS,HOME,API,read,identity,verify,entries,canonical,count,secret,channels,digest)
from lab import folder,bundle,replay,PLANS,limits,reserve
from sampling import grade
from server import load,event,calls_csv
from analysis import references,anomalies
from probes import program_tasks

def batches():
    return [p for p in sorted(RESULTS.glob('2*')) if (p/'seal.json').exists()]
@pytest.fixture(scope='session')
def samples():
    if not batches():pytest.skip('Requires signed live responses')
    return [(p,e['record']) for p in batches() for e in entries(p)]
def test_chain_and_totals(samples):
    pk=identity()[1]
    for p in batches():
        state=read(p/'state.json')
        assert state['n']==verify(p,pk)
        assert state['n']<=read(p/'meta.json')['planned']
        assert state['reserved']<=read(p/'meta.json')['cap']+.000001
        assert abs(state['reserved']-sum(r['reserve'] for q,r in samples if q==p))<.000001

def test_real_response_data(samples):
    for p,r in samples:
        if not r['ok']:
            assert r['error'] and r['reported_in'] is None
            continue
        body=r['response']
        choice=body['choices'][0]
        assert r['http']==200 and body['model']==r['model']
        assert r['answer']==(choice['message']['content'] or '')
        assert r['finish']==choice['finish_reason']
        assert r['score']==grade(r)
        assert r['ms']>=0 and r['started']<=r['ended']
        usage=body.get('usage') or {}
        assert r['reported_in']==usage.get('prompt_tokens',usage.get('input_tokens'))
        assert r['reported_out']==usage.get('completion_tokens',usage.get('output_tokens'))
        if None in (r['reported_in'],r['reported_out']):
            assert r['cost'] is None
            continue
        c=read(p/'meta.json')['channels'][r['task']['role']]
        assert r['cost']==pytest.approx((c['input']*r['reported_in']+c['output']*r['reported_out'])/1e6)

def test_recount(samples):
    for _,r in samples:
        enc=r['encoding']
        assert count(r['request']['messages'][0]['content'],enc)==r['local_in']
        if r['ok']:assert count(r['answer'],enc)==r['local_out']
        if r['visible_delta'] is not None:
            assert r['visible_delta']==r['reported_out']-(r['reasoning'] or 0)-r['local_out']
        if r['task']['kind'] in ('meter','context'):
            assert r['local_in']==r['task']['size']
        if None not in (r['reasoning'],r['reported_out']) and r['reasoning']>r['reported_out']:
            assert '推理量超过输出' in anomalies(r)

def test_capability_tasks():
    selected=list(program_tasks())
    assert len(selected)==6
    assert sum(len(t['expected']) for t in selected)==40

def test_capability_tests(samples):
    selected=list(program_tasks())
    actual={r['task']['case'] for _,r in samples if r['task']['kind']=='code' and r['ok']}
    assert actual.issubset({t['case'] for t in selected})
    context=[r for _,r in samples if r['task']['kind']=='context']
    if not context:pytest.skip('Requires context probes')
    for r in context:
        q=r['request']['messages'][0]['content']
        assert len(r['task']['positions'])==3
        for x in r['task']['expected']:assert q.count(x)==1

def test_reasoning_pairing(samples):
    tests=defaultdict(list)
    for p,r in samples:
        if r['task']['kind']!='reason' or read(p/'meta.json').get('parent'):continue
        tests[p,r['task']['case']].append(r['request'])
    if not tests:pytest.skip('Requires reasoning probes')
    for pair in tests.values():
        assert len(pair)==2
        assert {k['reasoning_effort'] for k in pair}=={'low','high'}
        assert pair[0]['messages']==pair[1]['messages']
        assert pair[0]['max_completion_tokens']==pair[1]['max_completion_tokens']

def test_fingerprint_groups_and_references(samples):
    actual=0
    for p in batches():
        data=load(p)
        fp=data['fingerprint']
        if fp:
            assert len(fp['detail'])<=12
            assert 0<=fp['ta']<=1 and 0<=fp['tb']<=1
            if fp['interval']:
                assert 0<=fp['interval'][0]<=fp['alpha']<=fp['interval'][1]<=1
            if all(c['url']==API for c in data['meta']['channels'].values()):assert not fp['independent']
            assert sum(sum(x['counts']['T']) for x in fp['detail'])==fp['n']
        bank=data['bank']
        if bank and bank['matched']:
            for x in bank['matched']:
                r=event(p,x['seq'])['record']
                assert x['text']==references()[r['request']['messages'][0]['content']][x['model']]['text']
                actual+=1
    if not actual:pytest.skip('Requires public bank matches')

def test_exact_replay(samples):
    seen=0
    for p,r in samples:
        meta=read(p/'meta.json')
        if not (r['task'].get('retest') and meta.get('parent')):continue
        src=folder(meta['parent'])
        old=event(src,r['task']['retest'])['record']
        assert r['request']['messages']==old['request']['messages']
        assert r['request']['model']==old['request']['model']
        if r['task'].get('params')==old['task'].get('params'):
            assert r['task']['cap']>=old['task']['cap']
        else:
            assert r['request'].get('thinking')=={'type':'disabled'}
            assert r['task']['kind']=='bank'
        seen+=1
    if not seen:pytest.skip('Requires a retest')

def test_exports_and_redaction(samples):
    forbidden=re.compile(rb'(?i)sk-[a-z0-9_-]{12,}|authorization\s*[:=]\s*bearer')
    for p in batches():
        rows=[r for q,r in samples if q==p]
        if not rows:continue
        assert not forbidden.search(canonical(load(p)))
        assert all('key' not in c for c in read(p/'meta.json')['channels'].values())
        assert not forbidden.search(canonical(event(p,1)))
        csvdata=calls_csv(p)
        assert not forbidden.search(csvdata)
        assert len(list(csv.DictReader(io.StringIO(csvdata.decode('utf-8-sig')))))==len(rows)
        with zipfile.ZipFile(io.BytesIO(bundle(p))) as z:
            assert set(z.namelist())=={'meta.json','events.jsonl','seal.json','state.json'}
            for f in z.namelist():
                raw=z.read(f)
                assert not forbidden.search(raw) and raw==(p/f).read_bytes()

def test_loopback_viewer(base_url):
    base=base_url
    s=requests.Session()
    s.trust_env=False
    site=s.get(base+'/',timeout=5)
    assert site.ok and 'MaaS 核验台' in site.content.decode()
    assert s.get(base+'/api/health',timeout=4).json()['service']=='maas-lab'
    d=s.get(base+'/api/snapshot',timeout=30).json()
    assert not d['bad']
    assert s.get(base+'/private/agicto.key',timeout=4).status_code==404
    assert s.get(base+'/api/snapshot',headers={'Host':'localhost'},timeout=4).status_code==403


def test_loopback_exports(samples,base_url):
    base=base_url
    s=requests.Session()
    s.trust_env=False
    p=batches()[0]
    for route in ('csv','bundle','verify','event'):
        r=s.get(base+'/api/'+route,params=dict(id=p.name,seq=1),timeout=8)
        assert r.ok
        if route=='bundle':assert r.content==bundle(p)
        if route=='csv':assert r.content==calls_csv(p)
        if route=='event':assert r.json()==event(p,1)
        if route=='verify':assert r.json()['verified']==read(p/'state.json')['n']
