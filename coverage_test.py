"""Check whether the two-reference explanation is compatible with categorical responses."""
from __future__ import annotations
import math
from functools import lru_cache
from scipy.special import betaincinv

@lru_cache(800)
def cell_interval(k,n,tail):
    # Two-sided Clopper-Pearson. Bonferroni allocation is across prompts, labels, and all three groups.
    lower=0. if k==0 else float(betaincinv(k,n-k+1,tail))
    upper=1. if k==n else float(betaincinv(k+1,n-k,1-tail))
    return lower,upper

def check(details):
    """Reject obvious reference gaps first. The empirical rule is not a calibrated test."""
    tail=.05/(2*3*4*max(1,len(details)))
    lo,hi=0.,1.
    misses=[]
    unseen=0
    enough=0
    for item in details:
        h=item['counts']
        n={role:sum(h[role]) for role in 'TAB'}
        if min(n.values())<1:continue
        stable=min(n.values())>=5
        enough+=stable
        novel=0
        for j in range(4):
            k,a,b=(h[c][j] for c in 'TAB')
            if a==0 and b==0:novel+=k
            # A common mixing weight must allow [L_T,H_T] to intersect the A/B envelope
            # for every answer on every prompt. Never assume the reference probabilities are exact.
            (tl,th),(al,ah),(bl,bh)=[cell_interval(h[c][j],n[c],tail) for c in 'TAB']
            for dx,dy in ((bl-al,th-al),(ah-bh,ah-tl)):
                if dx>0:hi=min(hi,dy/dx)
                elif dx<0:lo=max(lo,dy/dx)
                elif dy<0:hi=-1.
        unseen+=novel
        if stable and novel>=max(3,math.ceil(n['T']/2)):misses.append(item['case'])
    status=('outside' if hi<lo else 'uncovered' if len(misses)>=2 else
            'insufficient' if enough<8 else 'compatible')
    return dict(status=status,unseen=unseen,unsupported=misses,sufficient=enough,
                feasible=[lo,hi] if hi>=lo else None)

