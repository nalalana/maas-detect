"""Two independent signals from frozen, question-specific probability decisions.
Do not supply any test routing labels to assess()."""
from collections import Counter
from math import comb
from pathlib import Path
import hashlib
from core import digest

VERSION='parallel-signals-v2'
# Additional real calls only. Distinct proportions are frozen before new responses arrive.
CHALLENGE=[(20,4,16,1),(20,14,0,1)]

def code_hash():
    return hashlib.sha256(Path(__file__).read_bytes().replace(b'\r\n',b'\n')).hexdigest()

def observations(rows):
    return [(r['task']['case'],r['score'].get('pred','?')) for r in rows]

def controls(rows,blocks,skip=None):
    """Keep the original study's pure A and pure B arms. Exclude a scored control itself."""
    by_block={b['code']:('B' if b['true_b'] else 'A') for b in blocks
              if b['code']!=skip and not b['true_c'] and b['true_b'] in (0,b['n'])}
    table={}
    for r in rows:
        role=by_block.get(r['task']['block'])
        q=r['task']['case']
        pred=r['score'].get('pred','?')
        if not role or pred=='?':continue
        x=table.setdefault(q,{'A':[0,0],'B':[0,0]})[role]
        x[0]+=int(pred=='U')
        x[1]+=1
    return table

def tail(k,n,x,m):
    """Conditional upper-tail probability given the two observed margins."""
    return sum(comb(n,j)*comb(m,x+k-j) for j in range(k,min(n,k+x)+1))/comb(n+m,k+x)

def assess(obs,background):
    # B and unsupported responses can coexist. Never convert a B count to a billing or routing ratio.
    counts=Counter(pred for _,pred in obs)
    bq={q for q,p in obs if p=='B'}
    quality=len(obs)>=20 and counts['?']<=len(obs)*.1
    metrics=[]
    for q,rates in sorted(background.items()):
        here=[p for case,p in obs if case==q and p!='?']
        n=len(here)
        k=here.count('U')
        a,b=rates['A'],rates['B']
        if min(a[1],b[1])<12 or not n:continue
        raw=max(tail(k,n,*a),tail(k,n,*b))
        adj=min(1.,raw*len(background))
        metrics.append(dict(case=q,novel=k,n=n,A=a,B=b,adjusted=adj,flag=adj<=.05))
    hits=sum(x['flag'] for x in metrics)
    return dict(n=len(obs),missing=counts['?'],b=counts['B'],bq=len(bq),u=counts['U'],
                status='insufficient' if not quality else 'strong' if len(bq)>=2 else 'screen' if bq else 'quiet',
                outside=None if not quality or len(metrics)<3 else hits>=2,
                flagged=hits,metrics=metrics)

def lock(reference,head,background):
    if len(background)<3 or any(min(m['A'][1],m['B'][1])<12 for m in background.values()):
        raise ValueError('没有足够的已知对照')
    return dict(version=VERSION,control=reference,head=head,background=digest(background),rules=code_hash())

def review(rows,summary,base_rows,base_blocks,kind):
    chunks={}
    for r in rows:chunks.setdefault(r['task']['block'],[]).append(r)
    tests=[]
    bg=controls(base_rows,base_blocks)
    # Compute the two signals before comparing to the actual route counts.
    for block in summary['blocks']:
        code=block['code']
        ref=controls(base_rows,base_blocks,code) if kind=='retrospective' else bg
        z=assess(observations(chunks[code]),ref)
        tests.append(dict(code=code,**z))
    out=[]
    for s in summary.get('strata',[]):
        indices=[i for i,b in enumerate(summary['blocks']) if (b['n'],b['true_b'],b['true_c'])==(s['n'],s['b'],s['c'])]
        batch=[tests[i] for i in indices]
        out.append(dict(screen=sum(x['status'] in ('screen','strong') for x in batch),
                        strong=sum(x['status']=='strong' for x in batch),
                        outside=sum(x['outside'] is True for x in batch),
                        insufficient=sum(x['outside'] is None for x in batch),
                        joint=sum(x['outside'] and x['status']=='strong' for x in batch if x['outside'] is not None),
                        backed=sum(tests[i]['status']=='strong' and summary['blocks'][i]['matched_questions']>=2 for i in indices)))
    return dict(version=VERSION,kind=kind,tests=tests,strata=out)

