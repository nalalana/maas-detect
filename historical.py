"""Read-only regression checks for the legacy two-source estimator, on observed question groups."""
from collections import defaultdict
from scipy.optimize import minimize_scalar
from core import digest,identity,read,verify,entries,RESULTS
from coverage_test import check
from sources import fingerprint_preset
import math

def histograms(p):
    verify(p,identity()[1])
    sets=defaultdict(dict)
    for e in entries(p):
        row=e['record']
        if not row['ok'] or row['task']['kind']!='choice':continue
        choice=row['score'].get('choice')
        if choice not in ('A','B','C','D'):continue
        key=(row['task']['case'],digest({k:v for k,v in row['request'].items() if k!='model'}))
        sets[row['task']['role']].setdefault(key,[0,0,0,0])['ABCD'.index(choice)]+=1
    return sets

def replay(a,b,t):
    keys=sorted(set(a)&set(b)&set(t))
    if not keys:raise ValueError('没有相同题面与采样参数')
    details=[dict(case=q[0],counts=dict(A=a[q],B=b[q],T=t[q])) for q in keys]
    outcome=check(details)
    def loss(x):
        val=0.
        for q in keys:
            for i,n in enumerate(t[q]):
                pa=(a[q][i]+.5)/(sum(a[q])+2)
                pb=(b[q][i]+.5)/(sum(b[q])+2)
                val-=n*math.log((1-x)*pa+x*pb)
        return val
    estimate=min([0.,1.,float(minimize_scalar(loss,bounds=(0,1),method='bounded').x)],key=loss)
    return dict(**outcome,original_alpha=estimate,n=sum(sum(t[q]) for q in keys),questions=len(keys))

def reference_regression():
    # Compare two independent default runs with the latest matching tier campaign.
    groups={'tier':[],'default':[]}
    for p in sorted(RESULTS.glob('2*')):
        if not (p/'seal.json').is_file() or read(p/'state.json')['status']!='finished':continue
        kind=fingerprint_preset(read(p/'meta.json'))
        if kind:groups[kind].append(p)
    if len(groups['default'])<2 or not groups['tier']:return []
    paths=groups['default'][-2:]+groups['tier'][-1:]
    ids=[p.name for p in paths]
    data=[histograms(p) for p in paths]
    meta=[read(p/'meta.json') for p in paths]
    trials=[('1A','1B','2T'),('1A','1B','2B'),('1A','1B','3T'),
            ('3A','2A','3T'),('3A','2A','3B'),('3A','2A','2B')]
    out=[]
    for trial in trials:
        refs=[(int(s[0])-1,s[1]) for s in trial]
        models=[meta[i]['channels'][k]['model'] for i,k in refs]
        v=replay(*(data[i][k] for i,k in refs))
        out.append(dict(**v,models=models,other=models[2] not in models[:2],
                        sources=[dict(id=ids[i],role=k) for i,k in refs]))
    return out
