"""Derived metrics use only successful observed replies. Failures and exclusions remain inspectable."""
from collections import defaultdict,Counter
from functools import lru_cache
from itertools import product,groupby
import math, json, statistics as st
import numpy as np
from scipy import optimize, stats
from scipy.spatial.distance import jensenshannon
from core import EXT, RESULTS, read, entries, digest, verify
from sampling import lmfpd
from urllib.parse import urlsplit
from coverage_test import check as coverage_check

def groups(rows,key):
    d=defaultdict(list)
    for r in rows:d[key(r)].append(r)
    return d
def avg(values):
    xs=[x for x in values if x is not None]
    return round(st.mean(xs),6) if xs else None
def js(a,b):
    return float(jensenshannon(a,b,base=2)**2)
def choice_counts(rs):
    c=Counter(x['score'].get('choice') for x in rs)
    return [c[y] for y in 'ABCD']
def fisher4(a,b):
    # Exact conditional test with fixed margins. Enumerates possibilities; no simulated observations.
    total=sum(a)
    margins=[x+y for x,y in zip(a,b)]
    if not total or not sum(b) or max(total,sum(b))>50:return None
    weight=lambda v:math.prod(math.comb(n,k) for n,k in zip(margins,v))
    observed=weight(a)
    tail=0
    for v in product(*(range(min(n,total)+1) for n in margins[:3])):
        last=total-sum(v)
        if 0<=last<=margins[3]:
            w=weight((*v,last))
            if w<=observed:tail+=w
    return tail/math.comb(sum(margins),total)
def holm(ps):
    p=sorted(x for x in ps if x is not None)
    return min(1.,len(p)*p[0]) if p else None

def fingerprint(rows,meta):
    sets=groups(rows,lambda r:r['task']['case'])
    details=[]
    for case,rs in sorted(sets.items()):
        roles=groups(rs,lambda r:r['task']['role'])
        counts={k:choice_counts(roles[k]) for k in 'TAB'}
        if min(map(sum,counts.values()))<2:continue
        if len({digest([r['request']['messages'],r['task'].get('params')]) for r in rs})!=1:continue
        t,a,b=[counts[k] for k in 'TAB']
        details.append(dict(case=case,counts=counts,ab=js(a,b),ta=js(t,a),tb=js(t,b),
             p_ab=fisher4(a,b),p_ta=fisher4(t,a),prompt=rs[0]['request']['messages'][0]['content'],seq=rs[0]['seq']))
    if not details:return None
    # Constrained two-source conditional likelihood. Each prompt has its own distributions.
    t,a,b=[np.asarray([q['counts'][k] for q in details],dtype=float) for k in 'TAB']
    smooth=lambda x:(x+0.5)/(x.sum(axis=1,keepdims=True)+2)
    a,b=smooth(a),smooth(b)
    def nll(x):return float(-np.sum(t*np.log((1-x)*a+x*b)))
    opt=optimize.minimize_scalar(nll,bounds=(0,1),method='bounded')
    best=min((0.,float(opt.x),1.),key=nll)
    cutoff=nll(best)+float(stats.chi2.ppf(.95,1))/2
    root=lambda x:nll(x)-cutoff
    lo=0. if root(0)<=0 else optimize.brentq(root,0,best)
    hi=1. if root(1)<=0 else optimize.brentq(root,best,1)
    ch=meta['channels']
    hosts={k:urlsplit(ch[k]['url']).hostname for k in 'TAB'}
    independent=hosts['T'] not in (hosts['A'],hosts['B'])
    same_model=ch['T']['model']==ch['A']['model']
    pab=holm(x['p_ab'] for x in details)
    pta=holm(x['p_ta'] for x in details)
    distinct=pab is not None and pab<.05 and len(details)>=8
    informative=bool(np.max(abs(a-b))>1e-6)
    gate=coverage_check(details)
    usable=bool(informative and independent and same_model and distinct and gate['status']=='compatible')
    reason={'outside':'多题结果无法用同一混合系数解释，暂停估计。','uncovered':'多题反复出现参考样本未覆盖的选项，需检查其他型号或行为变化。','insufficient':'每组至少五次有效回答的题目不足八道。'}
    return dict(detail=details,n=int(t.sum()),excluded=len(rows)-sum(sum(sum(v) for v in x['counts'].values()) for x in details),coverage=gate,
        ab=avg(x['ab'] for x in details),ta=avg(x['ta'] for x in details),tb=avg(x['tb'] for x in details),
        alpha=best if usable else None,interval=[lo,hi] if usable else None,pab=pab,pta=pta,independent=independent,
        text=(reason[gate['status']] if gate['status'] in reason else
              '同渠道重复采样，只检验波动，无法据此估计实际混入率。' if not independent else
              'A 与目标型号不同，不能解释为同型号替换。' if not same_model else
              '参考分布可分性不足。' if not distinct else
              '目标与 A 的分布差异需复测并排查配置。' if pta is not None and pta<.05 else
              '未检出显著差异，仍需核实端点来源及采样量。'))

@lru_cache(1)
def detector():return lmfpd.load(source=str(EXT/'dubias/data'))
@lru_cache(1)
def references():
    # Three prespecified public queries, clean user prompts only.
    by_prompt=defaultdict(dict)
    for line in (EXT/'dubias/data/unified_reference.jsonl').read_bytes().splitlines():
        g=json.loads(line)
        mid=g['model']['id']
        if mid not in ('mimo-v2.6-flash','qwen3.8-flash'):continue
        for x in g['samples']:
            if x['system_prompt']=='' and x['text'] and len(x['prompt'])<800:
                by_prompt[x['prompt']][mid]=dict(id=x['id'],source_hash=digest(x),model=mid,channel=g['source']['channel'],text=x['text'])
    return by_prompt

def bank_results(rs):
    outputs=[dict(text=r['answer'],expected_count=r['task']['expected']) for r in rs
             if r['answer'] and (r['finish']!='length' or r['score'].get('numbers',0)>=r['task']['expected'])][:3]
    if not outputs:return {'decision':'unscorable','top':[],'used':0,'matched':[]}
    a=detector().analyze(outputs)
    matches=[]
    for r in rs:
        t=r['task']
        if not t.get('reference'):continue
        ref=references().get(r['request']['messages'][0]['content'],{})
        if not any(x['source_hash']==t['source_hash'] for x in ref.values()):continue
        def hist(s):
            v=lmfpd.parse_numbers(s)[:t['expected']]
            if len(v)<t['expected']*.55:return None
            return np.histogram(v,bins=np.linspace(.5,355.5,17))[0]
        current=hist(r['answer'])
        if current is None:continue
        for x in ref.values():
            v=hist(x['text'])
            if v is not None:matches.append(dict(case=t['case'],seq=r['seq'],js=js(current,v),**x))
    return dict(decision=a['decision'],top=a['results'][:5],used=a['used_outputs'],matched=matches,
                declared=next((i for i,v in enumerate(a['results'],1) if v['model']==rs[0]['request']['model']),None),
                diagnostics=a['diagnostics'],built=detector().built_at,limited=sum(r['finish']=='length' for r in rs))

def fit_usage(rs):
    good=[r for r in rs if r['local_in'] is not None and r['reported_in'] is not None]
    if len(set(r['local_in'] for r in good))<3:return None
    x,y=([r[k] for r in good] for k in ('local_in','reported_in'))
    fit=stats.linregress(x,y)
    width=float(stats.t.ppf(.975,len(x)-2))*float(fit.stderr)
    data=[]
    for lang,batch in sorted(groups(good,lambda r:r['task']['lang']).items()):
        prior=None
        for r in sorted(batch,key=lambda r:r['local_in']):
            a,b=r['local_in'],r['reported_in']
            slope=(b-prior[1])/(a-prior[0]) if prior and a>prior[0] else None
            data.append(dict(lang=lang,x=a,y=b,offset=b-a,slope=slope,seq=r['seq']))
            prior=a,b
    return dict(n=len(x),a=float(fit.slope),b=float(fit.intercept),lo=float(fit.slope-width),
                hi=float(fit.slope+width),points=data,flag=bool(fit.slope-width>1.01 and len(x)>=8))

def complete(r):
    return bool(r['ok'] and r['finish'] in ('stop','end_turn') and r['answer'].strip() and 'pass' in r['score'])

def output_regression(rows):
    out=[]
    for role,rs in groups(rows,lambda r:r['task']['role']).items():
        clean=[r for r in rs if r['finish']=='stop' and r['answer'].strip()
               and r['visible_delta'] is not None and (r['reasoning'] or 0)<=r['reported_out']]
        if not clean:continue
        x=[r['local_out'] for r in clean]
        y=[r['reported_out']-(r['reasoning'] or 0) for r in clean]
        points=[dict(seq=r['seq'],wanted=r['task']['size'],observed=r['local_out'],
                     adjusted=r['reported_out']-(r['reasoning'] or 0),offset=r['visible_delta'],
                     correct=r['score'].get('pass')) for r in sorted(clean,key=lambda z:z['task']['size'])]
        fit=None
        if len(x)>=6 and len(set(x))>=4 and max(x)-min(x)>=64:
            lr=stats.linregress(x,y)
            margin=stats.t.ppf(.975,len(x)-2)*lr.stderr
            a=float(lr.slope)
            b=float(lr.intercept)
            if math.isfinite(margin):
                fit=dict(a=a,b=b,lo=float(a-margin),hi=float(a+margin),
                         flag=bool(a-margin>1.01),max_residual=float(max(abs(a*u+b-v) for u,v in zip(x,y))))
        out.append(dict(role=role,model=rs[0]['request']['model'],excluded=len(rs)-len(clean),
                        fit=fit,points=points))
    return out

def capabilities(rs):
    items=[]
    for (k,role,effort),batch in sorted(groups(rs,lambda r:(r['task']['kind'],r['task']['role'],r['task'].get('effort',''))).items()):
        sc=[x['score'] for x in batch if 'pass' in x['score']]
        if not sc or k in ['meter','connection','echo']:continue
        finished=[r for r in batch if complete(r)]
        hits=sum(r['score']['pass'] for r in finished)
        total=len(sc)
        ci=stats.binomtest(hits,total).proportion_ci(method='wilson')
        items.append(dict(kind=k,role=role,effort=effort,n=total,correct=hits,complete=len(finished),
            empty=sum(not x['answer'].strip() for x in batch),lower=ci.low,upper=ci.high,
            units=sum(x.get('passed',0) for x in sc),unit_total=sum(x.get('total',0) for x in sc),
            len_stop=sum(x['finish']=='length' for x in batch),ms=round(st.median(x['ms'] for x in batch)),
            think=avg(x['reasoning'] for x in batch)))
    return items
def comparisons(rows):
    differences=[]
    for kind,rs in groups(rows,lambda r:r['task']['kind']).items():
        if kind not in ('math','code','instruction','precision','reason','context','output'):continue
        pair= ('high','low') if kind=='reason' else ('T','A' if any(x['task']['role']=='A' for x in rs) else 'B')
        left=right=ties=dropped=0
        distances=[]
        for _,g in groups(rs,lambda r:digest([r['request']['messages'],r['task']['cap']])).items():
            a=groups([r for r in g if complete(r)],lambda r:r['task'].get('effort',r['task']['role']))
            # Keep only comparable, complete pairs. Multiple repeats for one prompt get one vote.
            common=set.intersection(*[{x['task'].get('repeat') for x in a[k]} for k in pair])
            for k in pair:a[k]=[x for x in a[k] if x['task'].get('repeat') in common]
            dropped+=len(g)-sum(len(a[k]) for k in pair)
            if not common:continue
            l,h=[avg(x['score']['pass'] for x in a[k]) for k in pair]
            left+=int(l>h)
            right+=int(l<h)
            ties+=int(l==h)
            if kind=='precision':
                counts=[choice_counts(a[k]) for k in pair]
                if min(map(sum,counts)):distances.append(js(*counts))
        if left+right+ties+dropped:
            differences.append(dict(kind=kind,pair=pair,wins=left,loss=right,ties=ties,dropped=dropped,
                 p=float(stats.binomtest(left,left+right).pvalue) if left+right else None,js=avg(distances)))
    return differences
def anomalies(r):
    if not r['ok']:return [r['error'] or '调用失败']
    flags=[]
    if r['finish']=='length':flags.append('触达请求上限')
    if r['score'].get('grader_error'):flags.append('未评分')
    if r['finish']!='length' and 'pass' in r['score'] and not complete(r):flags.append('回答不完整')
    if complete(r) and r['score']['pass'] is False:flags.append('未通过')
    if r['task']['kind']=='route' and r['score'].get('pred','?')=='?':flags.append('概率不可用')
    if r['score'].get('choice')=='?':flags.append('选项无效')
    if r['task']['kind']=='bank' and r['score'].get('numbers',0)<.55*r['task']['expected']:flags.append('指纹样本不足')
    u=r['response'].get('usage') or {}
    pt,ct,reasons=r['reported_in'],r['reported_out'],r['reasoning']
    if pt is None or ct is None:flags.append('缺少用量')
    elif type(u.get('total_tokens'))==int and u['total_tokens']!=pt+ct:flags.append('总量不等于输入加输出')
    if ct is not None and reasons is not None and reasons>ct:flags.append('推理量超过输出')
    if pt is not None and r['cached'] is not None and r['cached']>pt:flags.append('缓存量超过输入')
    if r['visible_delta'] is not None and abs(r['visible_delta'])>2:flags.append('可见输出差额')
    if r['task']['kind']=='meter' and pt is not None and r['local_in'] is not None and abs(pt-r['local_in'])>max(32,r['local_in']*.03):flags.append('输入量偏差')
    return flags
def slim(r):
    t=r['task']
    return {**{k:r[k] for k in ('seq','started','ms','ok','http','model','reported_in','reported_out','cached','reasoning','visible_delta','local_in','local_out','finish','cost')},
        'kind':t['kind'],'role':t['role'],'case':t['case'],'effort':t.get('effort'),'flags':anomalies(r),
        'complete':complete(r),'block':t.get('block'),
        'score':r['score'],'requested':r['request']['model'],'positions':t.get('positions'),'size':t.get('size'),
        'request_id':r['request_id'],'response_id':r['response'].get('id') if r['ok'] else None,
        'result':(r['answer'][:70] or r['error'] or ''),'ref':t.get('retest')}
def summarize(p):
    meta,state=read(p/'meta.json'),read(p/'state.json')
    rows=[e['record'] for e in entries(p)]
    ok=[r for r in rows if r['ok']]
    by=groups(ok,lambda r:r['task']['kind'])
    fits={k:v for k,g in groups(by['meter'],lambda r:r['task']['role']).items() if (v:=fit_usage(g))}
    usage=[]
    for (role,model),rs in groups(ok,lambda r:(r['task']['role'],r['request']['model'])).items():
        ds=[r['visible_delta'] for r in rs if r['visible_delta'] is not None]
        usage.append(dict(role=role,model=model,n=len(rs),comparable=len(ds),same=ds.count(0),median=st.median(ds) if ds else None,
             counts=sorted(Counter(ds).items()),cache=sum(r['cached'] or 0 for r in rs),unavailable=len(rs)-len(ds)))
    fp=fingerprint(by['choice'],meta) if by['choice'] else None
    if fp:fp['excluded']+=sum(1 for r in rows if not r['ok'] and r['task']['kind']=='choice')
    return dict(meta=meta,state=state,rows=[slim(r) for r in rows],fits=fits,usage=usage,
        fingerprint=fp,bank=bank_results(by['bank']) if by['bank'] else None,
        capabilities=capabilities(ok),comparisons=comparisons(rows),
        output_fit=output_regression([r for r in rows if r['task']['kind']=='echo']))

