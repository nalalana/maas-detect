"""Offline fingerprints. The classifier is deliberately limited to the prompt key and response content."""
from __future__ import annotations
from dataclasses import dataclass
from collections import Counter,defaultdict
import math
import re

METHOD='tail-intervals-1'
LETTERS='ABCD'

@dataclass(frozen=True)
class Evidence:
    key:str
    letter:str
    intervals:tuple|None

def letter_of(answer):
    if not isinstance(answer,str):return '?'
    a=answer.strip().upper()
    return a if re.fullmatch('[ABCD]',a) else '?'

def observe(key,answer,probs=None):
    """An absent exact token below top-k has an upper bound, never an imputed probability."""
    letter=letter_of(answer)
    empty=Evidence(key,letter,None)
    if letter=='?' or not probs:return empty
    try:
        tokens=probs['content']
        if len(tokens)!=1 or letter_of(tokens[0]['token'])!=letter:return empty
        top=tokens[0]['top_logprobs']
        if len(top)<5:return empty
        logs={}
        for x in top[:5]:
            raw,val=x['token'],x['logprob']
            if (not isinstance(raw,str) or raw in logs or type(val) not in (float,int)
                    or not math.isfinite(val) or val>0.002 or val<=-1000):return empty
            logs[raw]=val
        if tokens[0]['token'] not in logs or abs(tokens[0]['logprob']-logs[tokens[0]['token']])>.01:return empty
        if sum(math.exp(x) for x in logs.values())>1.005:return empty
        if sum(math.exp(logs[k]) for k in LETTERS if k in logs)<.90:return empty
        if len(set(LETTERS).intersection(logs))<2:return empty
        peak=max(logs.values())
        bound=max(-32.,min(logs.values())-peak)
        pairs=tuple((max(-32.,logs[k]-peak),)*2 if k in logs else (-32.,bound) for k in LETTERS)
        return Evidence(key,letter,pairs)
    except (KeyError,IndexError,TypeError,AttributeError,ValueError,OverflowError):
        return empty

def distance(p,q):
    # Minimum RMS log-gap over the consistent values of the censored alternatives.
    return math.sqrt(sum(max(0.,a-d,c-b)**2 for (a,b),(c,d) in zip(p,q))/4)

def prototype(pool):
    points=[o.intervals for o in pool if o.intervals]
    if len(points)<5:return None
    hist=Counter(points)
    values=tuple(hist)
    neighbor={v:min((distance(v,z) for z in values if z!=v),default=0.)
              if count==1 else 0. for v,count in hist.items()}
    ordered=sorted(neighbor[t] for t in points)
    q95=ordered[math.ceil(.95*len(points))-1]
    # Floor covers small drift. Cap bounds the influence of a rare uncontrolled response.
    radius=min(1.8,max(.90,q95*1.25+.25))
    return dict(points=values,radius=radius,n=len(points))

def bank_for(observations):
    by=defaultdict(list)
    for x in observations:by[x.key].append(x)
    return {q:v for q,g in by.items() if (v:=prototype(g)) is not None}

def nearest(x,points):
    return min(distance(x,p) for p in points)

def assign(obs,baseline,candidate):
    """Only A and B participate. Candidate lookup occurs after rejection."""
    a,b=baseline.get(obs.key),candidate.get(obs.key)
    if not a or not b or not obs.intervals:return dict(pred='?',da=None,db=None)
    da,db=nearest(obs.intervals,a['points']),nearest(obs.intervals,b['points'])
    if da>a['radius'] and db>b['radius']:what='U'
    elif abs(da-db)<.4:what='?'
    elif da<=a['radius'] and da<db:what='A'
    elif db<=b['radius'] and db<da:what='B'
    else:what='?'
    return dict(pred=what,da=round(da,4),db=round(db,4),ra=round(a['radius'],4),rb=round(b['radius'],4))

def lookup(obs,others):
    matches=[]
    if obs.intervals:
        for label,bank in others.items():
            if obs.key not in bank:continue
            point=bank[obs.key]
            d=nearest(obs.intervals,point['points'])
            if d<=point['radius']:matches.append((d,label))
    matches.sort()
    if not matches or (len(matches)>1 and matches[1][0]-matches[0][0]<.4):return None
    return matches[0][1]

def window(obs,a,b,others=None):
    items=[assign(o,a,b) for o in obs]
    counts=Counter(t['pred'] for t in items)
    n=len(items)
    questions=lambda k:{o.key for o,t in zip(obs,items) if t['pred']==k}
    bq,uq=len(questions('B')),len(questions('U'))
    cover={o.key for o,t in zip(obs,items) if t['pred']!='?'}
    enough=n>=20 and counts['?']<=.1*n and len(cover)>=3
    def label(k,num):
        if not enough:return 'insufficient'
        return 'cross' if num>=2 else 'single' if counts[k] else 'none'
    # Do not use any candidate library to decide if a sample is novel.
    names=defaultdict(set)
    for o,x in zip(obs,items):
        if x['pred']=='U':
            hit=lookup(o,others or {})
            x['similar']=hit
            if hit:names[hit].add(o.key)
    supported=sorted(k for k,v in names.items() if len(v)>=2)
    return dict(n=n,usable=n-counts['?'],a=counts['A'],b=counts['B'],u=counts['U'],bq=bq,uq=uq,
                candidate=label('B',bq),novel=label('U',uq),
                similar=supported[0] if len(supported)==1 and enough else None,items=items)

def letters(observations):
    out=defaultdict(Counter)
    for x in observations:
        if x.letter in tuple(LETTERS):out[x.key][x.letter]+=1
    return dict(out)

def text_window(obs,ref_a,ref_b):
    """A batch-level categorical comparison. No log probabilities or per-call identity claims."""
    target=letters(obs)
    details=[]
    events=[]
    for q,c in sorted(target.items()):
        a,b=ref_a.get(q,{}),ref_b.get(q,{})
        na,nb,nt=sum(a.values()),sum(b.values()),sum(c.values())
        if min(na,nb)<5:continue
        signed=0.
        unseen=rare=0
        for k,u in c.items():
            x,y=a.get(k,0),b.get(k,0)
            if x==y==0:
                unseen+=u
                continue
            signed+=u*math.log(((y+.5)/(nb+2))/((x+.5)/(na+2)))
            if x==0 and y/nb>=.5:rare+=u
        # Limit the weight of a heavily repeated prompt, so one task cannot decide the test.
        score=max(-4.,min(4.,signed))
        details.append(dict(key=q,n=nt,unseen=unseen,rare=rare,score=round(score,5),
                            a=[a.get(k,0) for k in LETTERS],b=[b.get(k,0) for k in LETTERS],
                            target=[c[k] for k in LETTERS]))
    enough_keys={d['key'] for d in details}
    for o in obs:
        q,k=o.key,o.letter
        if q not in enough_keys or k=='?':events.append('missing');continue
        x,y=ref_a[q].get(k,0),ref_b[q].get(k,0)
        events.append('unseen' if not x and not y else
                      'rare' if not x and y/sum(ref_b[q].values())>=.5 else 'common')
    n=sum(x['n'] for x in details)
    strong=[x for x in details if x['n']>=3]
    unusual=sum(x['unseen']>=max(2,math.ceil(.5*x['n'])) for x in strong)
    rare_questions=sum(x['rare']>0 for x in details)
    score=sum(x['score'] for x in details)
    pos=sum(x['score']>=1 for x in strong)
    neg=sum(x['score']<=-1 for x in strong)
    if n<18 or n<.9*len(obs) or len(strong)<4:label='insufficient'
    elif unusual>=2:label='outside'
    elif score>=5 and pos>=2:label='B'
    elif score<=-5 and neg>=2:label='A'
    else:label='ambiguous'
    return dict(n=len(obs),usable=n,questions=len(details),score=round(score,3),verdict=label,
                unseen=sum(x['unseen'] for x in details),unusual=unusual,
                rare=sum(x['rare'] for x in details),rq=rare_questions,
                events=events,details=details)

def coverage(prob,n,questions=5):
    """Analytic chance of actually drawing alternative requests, not detection accuracy."""
    if not 0<prob<1 or n<1 or questions<1:raise ValueError('抽样参数不正确')
    none=(1-prob)**n
    lengths=Counter(n//questions+(q<n%questions) for q in range(questions))
    one_question=sum(m*((1-prob)**(n-count)-none) for count,m in lengths.items())
    return dict(n=n,prob=prob,one=1-none,cross=max(0.,1-none-one_question),
                n95=math.ceil(math.log(.05)/math.log1p(-prob)))

