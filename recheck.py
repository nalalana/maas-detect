"""Evaluate unaltered signed blocks. No synthesis, pooling of target answers across arms or API calls."""
from __future__ import annotations
import argparse, json
from collections import Counter, defaultdict
from core import digest,read
from vault import verified,describe,backup_path,archived
import openfinger as fp
from rare_signals import compare

from sources import discover

def signature(r):
    return digest({k:v for k,v in r['request'].items() if k!='model'})

def qid(r):
    return r['task']['case']

def extract(row,text=False):
    ans=row['answer'] if row['ok'] and row['finish']=='stop' else ''
    probs=None if text or not ans else row['response']['choices'][0].get('logprobs')
    return fp.observe(qid(row),ans,probs)

def unique_ids(rows):
    tokens=[r['response'].get('id') for r in rows if r['ok'] and r['response'].get('id')]
    if len(tokens)!=len(set(tokens)):raise ValueError('有重复响应 ID，已停止复用')
    return set(tokens)

def forms(rows):
    template={}
    for r in rows:
        sig=signature(r)
        if template.setdefault(qid(r),sig)!=sig:raise ValueError('同名题目参数不一致')
    return template

def matches(template,rows):
    if any(template.get(qid(r))!=signature(r) for r in rows):
        raise ValueError('题目、采样参数或概率选项与参考不符，禁止合并')

def group_by(rows,field):
    by=defaultdict(list)
    for r in rows:by[r['task'][field]].append(r)
    return by

def native_reference(run):
    selected=[r for r in run.rows if r['task']['role'] in ('A','B') and r['task']['kind']=='choice']
    if not selected or any('logprobs' in r['request'] or 'top_logprobs' in r['request'] for r in selected):
        raise ValueError('需使用原生无概率参考组')
    labels=group_by(selected,'role')
    by_role=[fp.letters(extract(r,True) for r in labels[k]) for k in ('A','B')]
    if min(map(len,by_role))<4:raise ValueError('纯文本参考题不足')
    return dict(templates=forms(selected),refs=by_role,ids=unique_ids(selected),
                models={k:run.meta['channels'][k]['model'] for k in 'AB'})

def native_group(ref,run,role,rs):
    matches(ref['templates'],rs)
    if unique_ids(rs)&ref['ids']:raise ValueError('参考与待测响应重叠')
    t=fp.text_window([extract(x,True) for x in rs],*ref['refs'])
    return dict(id=run.id,role=role,seqs=[r['seq'] for r in rs],
                model=run.meta['channels'][role]['model'],**t)

def with_library(runs,ref,run,role,samples,library):
    rid=run.id
    g=native_group(ref,run,role,samples)
    g['similar']=None
    if g['verdict']=='outside':
        # Candidate lookup cannot influence the initial outside verdict.
        extra=[x for other in library if other!=rid
               for x in runs[other].rows if x['task']['role']=='B']
        if unique_ids(extra)&unique_ids(samples):raise ValueError('检索库重复收录待测响应')
        matches(ref['templates'],extra)
        c=fp.letters(extract(x,True) for x in extra)
        support=set()
        for x,reason in zip(samples,g['events']):
            if reason!='unseen':continue
            q=qid(x)
            if q in c and c[q][fp.letter_of(x['answer'])]>=sum(c[q].values())*.5:support.add(q)
        if len(support)>=2:g['similar']=extra[0]['request']['model']
    return g

def plain_review(runs,sources):
    main=sources.plain
    ref=native_reference(runs[main])
    data=[]
    for rid in (*sources.standard,*sources.tier):
        group=group_by(runs[rid].rows,'role')
        for r in ('T',) if rid==main else ('T','A','B'):
            data.append(with_library(runs,ref,runs[rid],r,group[r],sources.standard))
    return dict(id=main,models=ref['models'],groups=data)

def control_groups(base):
    """Use complete pure arms only. No test block may supply training or lookup observations."""
    raw=group_by(base.rows,'block')
    selected={}
    for code,group in raw.items():
        roles={t['task']['role'] for t in group}
        if len(roles)==1 and len(group)>=20 and next(iter(roles)) in 'ABC':
            selected[code]=(group[0]['task']['role'],group)
    return selected

def reference(train,base,controls,exclude=None):
    # Only samples from A/B are supplied to the novelty detector. C is an optional second-stage lookup.
    pure={k:[r for code,(role,rows) in controls.items() if role==k and code!=exclude for r in rows]
          for k in 'ABC'}
    for role in 'AB':
        if train.meta['channels'][role]!=base.meta['channels'][role]:
            raise ValueError('概率参考来源不一致')
        pure[role].extend(x for x in train.rows if x['task']['role']==role)
    records=pure['A']+pure['B']+pure['C']
    templates=forms(records)
    lib={k:[extract(x) for x in v] for k,v in pure.items()}
    cmp={k:fp.bank_for(lib[k]) for k in 'AB'}
    others={base.meta['channels']['C']['model']:fp.bank_for(lib['C'])} if lib['C'] else {}
    return dict(ids=unique_ids(records),templates=templates,a=cmp['A'],b=cmp['B'],
                text=[fp.letters(lib[k]) for k in 'AB'],others=others)

def classify(rs,ref):
    matches(ref['templates'],rs)
    if unique_ids(rs)&ref['ids']:raise ValueError('目标响应参与了参考，已中止')
    obs=[extract(x) for x in rs]
    z=fp.window(obs,ref['a'],ref['b'],ref['others'])
    # Independent, content-only path, including runs where logprobs was requested and suppressed.
    text=fp.text_window([extract(x,True) for x in rs],*ref['text'])
    z['text']=text
    z['mode']='reply' if z['candidate']=='insufficient' else 'prob'
    z['seqs']=[r['seq'] for r in rs]
    return z

def reveal(block,rs):
    actual=Counter(r['task']['role'] for r in rs)
    out=dict(**block,real_b=actual['B'],real_c=actual['C'])
    for role in 'BC':
        kind='U' if role=='C' else 'B'
        out['matched_'+role.lower()]=sum(r['task']['role']==role and x['pred']==kind
                  for x,r in zip(block['items'],rs))
    return out

def summarize_groups(blocks):
    by=defaultdict(list)
    for x in blocks:by[x['n'],x['real_b'],x['real_c']].append(x)
    def signal(g,key):
        return dict(any=sum(x[key] in ('single','cross') for x in g),cross=sum(x[key]=='cross' for x in g))
    out=[]
    for (n,b,c),g in sorted(by.items()):
        out.append(dict(n=n,b=b,c=c,k=len(g),known=signal(g,'candidate'),novel=signal(g,'novel'),
                     similar=sum(bool(x['similar']) for x in g),insufficient=sum(x['candidate']=='insufficient' for x in g),
                     matched_b=sum(x['matched_b'] for x in g),matched_c=sum(x['matched_c'] for x in g),
                     rare=sum(x['text']['rare']>0 for x in g),
                     codes=[x['code'] for x in g]))
    return out

def score_trial(train,base,run):
    controls=control_groups(base)
    standard=reference(train,base,controls)
    assigned=run.meta['plan'] in ('blind','lottery')
    if run.meta['plan']=='lottery':
        from livecheck import verify_plan
        verify_plan(run)
    if assigned:
        for k in {r['task']['role'] for r in run.rows}:
            if run.meta['channels'][k]!=base.meta['channels'][k]:raise ValueError('核对渠道与对照不一致')
    plans=group_by(run.rows,'block')
    scored=[]
    for code,rs in plans.items():
        ref=reference(train,base,controls,code) if run.id==base.id and code in controls else standard
        scored.append(dict(code=code,**classify(rs,ref)))
    d=dict(id=run.id,plan=run.meta['plan'],replay=run.id==base.id,blocks=scored)
    samples={role:[extract(x) for x in train.rows if x['task']['role']==role] for role in 'AB'}
    normal=[extract(x) for role,group in controls.values() if role=='A' for x in group]
    if not assigned:
        rates=compare(samples,normal,{code:[extract(x) for x in group] for code,group in plans.items()})
        for b in d['blocks']:b['rates']=rates[b['code']]
        return d
    blocks=[reveal(x,plans[x['code']]) for x in scored]
    matrix={k:{z:0 for z in ('A','B','U','?')} for k in 'ABC'}
    old={k:dict.fromkeys(('A','B','U','?'),0) for k in 'ABC'}
    for block in blocks:
        for r,x in zip(plans[block['code']],block['items']):
            actual=r['task']['role']
            matrix[actual][x['pred']]+=1
            old[actual][r['score'].get('pred','?')]+=1
    strata=summarize_groups(blocks)
    cohorts={i:[extract(x) for code in g['codes'] for x in plans[code]]
             for i,g in enumerate(strata) if run.id!=base.id or g['c'] or g['b']}
    for i,stats in compare(samples,normal,cohorts).items():strata[i]['rates']=stats
    d.update(blocks=blocks,matrix=matrix,old=old if run.meta['plan']=='blind' else None,
             strata=strata)
    return d

def survey(runs):
    v=describe(runs)
    v['backup']=backup_path(runs).name if backup_path(runs).is_file() else None
    v['method']=fp.METHOD
    v['updated_method']=[]
    src=discover(runs)
    v['native']=plain_review(runs,src) if src.plain else None
    v['experiments']=[]
    v['pending']=[]
    if src.base:
        base=runs[src.base]
        v['sources']=dict(train=src.controls[src.base],reference=base.id,
                          models={k:base.meta['channels'][k]['model'] for k in 'ABC'})
    for rid,run in runs.items():
        m=run.meta
        if m['plan'] not in ('blind','monitor','lottery','watch','plain'):continue
        if read(run.path/'state.json')['status']!='finished':
            v['pending'].append(rid)
            continue
        if m['plan'] in ('watch','lottery','plain'):
            from livecheck import verify_plan,version
            if any(k not in runs or runs[k].head!=head for k,head in m['anchors'].items()):
                raise ValueError('本轮的参考样本签名已变化')
            verify_plan(run)
            if m['algorithm']!=version():v['updated_method'].append(rid)
            if m['plan']=='plain':
                ref=native_reference(runs[m['text_ref']])
                g=with_library(runs,ref,run,'T',run.rows,src.standard)
                g['reference']=m['text_ref']
                v['native']['groups'].insert(0,g)
                continue
        base_id=src.control_for(m)
        if base_id:
            v['experiments'].append(score_trial(runs[src.controls[base_id]],runs[base_id],run))
    v['coverage']=[fp.coverage(rate,n) for rate in (.005,.01,.02,.05,.10) for n in (20,100,300,500)]
    return v

if __name__=='__main__':
    arg=argparse.ArgumentParser(description='只读复算历史问答，无网络调用')
    arg.add_argument('--details',action='store_true')
    arg.add_argument('--archive',help='直接读取已签名的本机 ZIP 备份')
    arg.add_argument('--public-key',help='原核验台的 Ed25519 公钥，仅用于独立备份校验')
    args=arg.parse_args()
    if args.archive:
        with archived(args.archive,args.public_key) as runs:v=survey(runs)
    else:
        if args.public_key:arg.error('--public-key 需要指定 --archive')
        v=survey(verified())
    if not args.details:
        for d in v['experiments']:
            if d.get('matrix'):d.pop('blocks')
            else:
                for b in d['blocks']:
                    for k in ('items','seqs','text'):b.pop(k)
        if v.get('native'):
            for g in v['native']['groups']:
                for k in ('events','details','seqs'):g.pop(k)
        for k in ('coverage','runs'):v.pop(k)
    print(json.dumps(v,ensure_ascii=False,indent=2))
