"""Decision rules for rerouting experiments. No IDs, model names or timing in the classifier."""
from __future__ import annotations
import math, re
from collections import Counter, defaultdict
from statistics import median
from dataclasses import dataclass

VERSION='top5-choice-v1'
LABELS='ABCD'
CUTOFF=12.0

@dataclass(frozen=True)
class Observation:
    question:str
    answer:str
    vector:tuple[float,...] | None

def observe(question, answer, probabilities):
    """Reduce to the first sampled letter and its marginal top-k probabilities."""
    letter=answer.strip()
    if not re.fullmatch('[A-D]',letter):return Observation(question,'?',None)
    fallback=Observation(question,letter,None)
    try:
        tokens=probabilities['content']
        if len(tokens)!=1 or tokens[0]['token'].strip()!=letter:return fallback
        masses=Counter()
        seen=set()
        for t in tokens[0]['top_logprobs']:
            raw=t['token']
            x=t['logprob']
            if not isinstance(raw,str) or raw in seen or type(x) not in (int,float) or not math.isfinite(x) or x>0.002:
                return fallback
            seen.add(raw)
            if raw.strip() in tuple(LABELS):masses[raw.strip()]+=math.exp(x)
        # Missing alternatives are censored at a finite log gap, never treated as zero probability.
        if not .90<=sum(masses.values())<=1.005 or len(masses)<2 or not masses[letter]:return fallback
        peak=max(masses.values())
        v=tuple(math.log(max(math.exp(-CUTOFF),masses[k]/peak)) for k in LABELS)
        return Observation(question,letter,v)
    except (KeyError,IndexError,TypeError,AttributeError,ValueError,OverflowError):
        return fallback

def distance(a,b):
    return math.sqrt(sum((x-y)**2 for x,y in zip(a,b))/4)

def center(observations):
    pts=[o.vector for o in observations if o.vector is not None]
    if len(pts)<5:return None
    point=[median(values) for values in zip(*pts)]
    scatter=max(distance(x,point) for x in pts)
    return dict(center=point,spread=scatter,n=len(pts),
                counts=[sum(o.answer==a for o in observations if o.vector is not None) for a in LABELS])

def train(references):
    by=defaultdict(lambda:defaultdict(list))
    for label,o in references:
        if label not in ('A','B'):raise ValueError('参考集只允许 A、B')
        by[o.question][label].append(o)
    bank={}
    for q,classes in sorted(by.items()):
        a,b=(center(classes[l]) for l in 'AB')
        if not a or not b:continue
        gap=distance(a['center'],b['center'])
        for x in [a,b]:
            x['radius']=min(.34*gap,max(.8,1.35*x['spread']+.38))
        quality=gap/(1+a['spread']+b['spread'])
        bank[q]=dict(A=a,B=b,gap=gap,quality=quality,selected=False)
    order=sorted(bank,key=lambda q:-bank[q]['quality'])
    # Selection is based exclusively on the reference runs, prior to testing C or the mixed groups.
    selected=[q for q in order if bank[q]['gap']>=3 and bank[q]['quality']>=1.40][:5]
    if len(selected)<3:raise ValueError('可分且稳定的题目不足，请重新采样')
    for q in selected:bank[q]['selected']=True
    return dict(version=VERSION,items=bank,selected=selected)

def decide(bank,o:Observation):
    if bank['version']!=VERSION:raise ValueError('判别规则版本不一致')
    item=bank['items'].get(o.question)
    pred=dict(choice=o.answer,letter='?',pred='?',da=None,db=None)
    if not item or not item['selected'] or o.answer=='?':return pred
    # Label-only benchmark on the SAME requests. Ties abstain.
    ca,cb=[(item[i]['counts'][LABELS.index(o.answer)]+.5)/(item[i]['n']+2) for i in 'AB']
    pred['letter']='A' if ca>cb else ('B' if cb>ca else '?')
    if o.vector is None:return pred
    ds=[distance(o.vector,item[i]['center']) for i in 'AB']
    pred.update(da=round(ds[0],5),db=round(ds[1],5))
    which='A' if ds[0]<ds[1] else 'B'
    if min(ds)<=item[which]['radius'] and abs(ds[0]-ds[1])>=.20*item['gap']:
        pred['pred']=which
    else:pred['pred']='U'
    return pred

def block_decision(calls):
    """Input pairs are (question, predicted letter/class only). Do not pass routing labels."""
    counts=Counter(p for _,p in calls)
    n=len(calls)
    distinct=lambda k:len({q for q,p in calls if p==k})
    if n<20 or counts['?']>.1*n:
        label='insufficient'
    elif counts['U']>=max(2,math.ceil(.1*n)) and distinct('U')>=2:
        label='unknown'
    elif counts['B']>=2 and distinct('B')>=2:
        label='strong'
    elif counts['B']:
        label='screen'
    elif counts['U']:
        label='review'
    else:label='quiet'
    return dict(status=label,n=n,a=counts['A'],b=counts['B'],unknown=counts['U'],missing=counts['?'],
                b_questions=distinct('B'),screen=label in ('strong','screen'),strong=label=='strong')

