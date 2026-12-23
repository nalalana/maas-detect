"""Fixed-reference, question-stratified checks for rare candidate signals."""
from collections import defaultdict
from math import comb
import openfinger as fp

def upper(by_query,control):
    # Condition on per-prompt sample sizes and total signals in both arms.
    # Convolve finite hypergeometric distributions; no bootstrap or generated responses.
    dist=[1.]
    hits=total=ctrl_hits=ctrl_n=0
    for key in sorted(set(by_query)&set(control)):
        k,n=by_query[key]
        j,m=control[key]
        if not m or not n:continue
        hits+=k
        total+=n
        ctrl_hits+=j
        ctrl_n+=m
        s=k+j
        denom=comb(n+m,s)
        mass=[comb(n,i)*comb(m,s-i)/denom for i in range(min(n,s)+1)]
        following=[0.]*(len(mass)+len(dist)-1)
        for i,a in enumerate(dist):
            for h,b in enumerate(mass):following[i+h]+=a*b
        dist=following
    return dict(hits=hits,n=total,baseline=ctrl_hits,control=ctrl_n,
                p=min(1.,sum(dist[hits:])) if total>=18 and ctrl_n>=20 else None)

def compare(train,normal,targets):
    # Neither training nor prompt selection reads the potential mixture or the comparison controls.
    banks=[fp.bank_for(train[k]) for k in 'AB']
    counts=[fp.letters(train[k]) for k in 'AB']
    def tally(batch,mode):
        tally=defaultdict(lambda:[0,0])
        for obs in batch:
            q=obs.key
            if mode=='prob':
                item=fp.assign(obs,*banks)
                if item['pred']=='?':continue
                signal=item['pred']=='B'
            else:
                if obs.letter=='?' or any(q not in d for d in counts):continue
                a,b=[d[q] for d in counts]
                signal=not a[obs.letter] and b[obs.letter]>=.5*sum(b.values())
            tally[q][0]+=int(signal)
            tally[q][1]+=1
        return tally
    result={}
    for mode in ('prob','text'):
        ref=tally(normal,mode)
        for k,batch in targets.items():
            s=upper(tally(batch,mode),ref)
            if s['n']<.9*len(batch):s['p']=None
            s['adjusted']=min(1.,s['p']*len(targets)) if s['p'] is not None else None
            s['supported']=s['adjusted'] is not None and s['adjusted']<=.05
            result.setdefault(k,{})[mode]=s
    return result

