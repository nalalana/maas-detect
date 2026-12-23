"""Score sealed trials. No controls in this file participate in fitting blind.py."""
from collections import Counter,defaultdict
from scipy.stats import binomtest
from core import digest,entries,read,identity,verify
from trial import assignment,calibration,rules_hash,signature,observation
import blind

def ci(k,n):
    if not n:return None
    interval=binomtest(k,n).proportion_ci(method='wilson')
    return [float(interval.low),float(interval.high)]

def comparisons(rows):
    use=[r for r in rows if r['score'].get('pred','?')!='?' and r['task']['role'] in ('A','B')]
    result={}
    for field in ('letter','pred'):
        hits=sum(r['score'][field]==r['task']['role'] for r in use)
        reject=sum(r['score'][field] in ('U','?') for r in use)
        result[field]=dict(n=len(use),hits=hits,rejected=reject,errors=len(use)-hits-reject)
    return result

def paired_changes(rows):
    # Use the same replies and abstentions as comparisons(). Only score a gain for a correct call.
    delta=Counter()
    for r in rows:
        truth=r['task']['role']
        s=r['score']
        if truth not in ('A','B') or s.get('pred','?')=='?':continue
        old=s['letter']==truth
        new=s['pred']==truth
        delta['both' if new and old else 'neither' if not (new or old) else 'gain' if new else 'loss']+=1
        if s['letter']=='?' and new:delta['ties_resolved']+=1
        if s['letter'] in ('A','B') and not old and new:delta['errors_fixed']+=1
    return {k:delta[k] for k in ('both','neither','gain','loss','ties_resolved','errors_fixed')}

def validate(meta,rows):
    # Original responses remain intact. Independently replay every prediction with the frozen model.
    model=meta['bank']
    if meta['rules_hash']!=rules_hash() or meta['bank_hash']!=digest(model):
        raise ValueError('评分规则或基线已变更')
    if len(rows)!=meta['planned']:raise ValueError('计划未执行完')
    sample_ids=set()
    for r in rows:
        task=r['task']
        if (task['reference_run']!=meta['reference'] or task['case'] not in model['selected']
                or signature(r)!=model['hashes'][task['case']]):
            raise ValueError('题面或采样参数不一致')
        if r['ok']:
            s=r['response'].get('id')
            if s and s in sample_ids:raise ValueError('响应 ID 重复')
            sample_ids.add(s)
            pred=blind.decide(model,observation(r))
            if pred!=r['score']:raise ValueError('盲判复算不一致')
    if meta['plan']=='blind' and digest(sorted(assignment(r['task']) for r in rows))!=meta['assigned_hash']:
        raise ValueError('路由与预先封存的任务不一致')

def grouped_predictions(rows):
    observed=defaultdict(list)
    for r in rows:
        observed[r['task']['block']].append((r['task']['case'],r['score'].get('pred','?')))
    return {code:blind.block_decision(obs) for code,obs in observed.items()}

def reveal(meta,rows):
    validate(meta,rows)
    predicted=grouped_predictions(rows)
    if meta['plan']=='monitor':
        return dict(blocks=[dict(**v,code=k,seqs=[r['seq'] for r in rows if r['task']['block']==k])
                           for k,v in predicted.items()])
    # Reveal the assignment only after blind decisions for all blocks have been made.
    blocks=[]
    groups=defaultdict(list)
    for r in rows:
        t=r['task']
        if meta['channels'][t['role']]['model']!=r['request']['model']:raise ValueError('路由型号不一致')
        groups[t['block']].append(r)
    matrix={l:{p:0 for p in ('A','B','U','?')} for l in ('A','B','C')}
    mismatch=0
    for code,group in sorted(groups.items()):
        actual=Counter(r['task']['role'] for r in group)
        n=len(group)
        if sorted(r['task']['slot'] for r in group)!=list(range(n)):raise ValueError('槽位缺失或重复')
        for r in group:
            matrix[r['task']['role']][r['score'].get('pred','?')]+=1
            if r['ok'] and not (r['model']==r['request']['model'] or (r['model'] or '').startswith(r['request']['model']+'-')):
                mismatch+=1
        ok_b=sum(r['task']['role']=='B' and r['score'].get('pred','?')!='?' for r in group)
        b_questions={r['task']['case'] for r in group if r['task']['role']=='B'}
        matched={r['task']['case'] for r in group if r['task']['role']=='B' and r['score'].get('pred')=='B'}
        blocks.append(dict(code=code,**predicted[code],true_b=actual['B'],true_c=actual['C'],usable_b=ok_b,
                  assigned_questions=len(b_questions),matched_questions=len(matched),
                  seqs=sorted(r['seq'] for r in group),
                  cost=sum(r['cost'] or 0.0 for r in group)))
    design=Counter()
    for n,b,c,k in meta['design']:design[n,b,c]+=k
    actual=Counter((x['n'],x['true_b'],x['true_c']) for x in blocks)
    if actual!=design:raise ValueError('试验组与预设分配不一致')
    strata=[]
    for n,b,c,k in meta['design']:
        batch=[x for x in blocks if (x['n'],x['true_b'],x['true_c'])==(n,b,c)]
        counts=Counter(x['status'] for x in batch)
        primary=counts['strong']
        any_b=primary+counts['screen']
        strata.append(dict(n=n,b=b,c=c,k=k,strong=primary,screen=any_b,unknown=counts['unknown'],
                 quiet=counts['quiet'],review=counts['review'],insufficient=counts['insufficient'],
                 possible=sum(x['assigned_questions']>=2 for x in batch),
                 supported=sum(x['matched_questions']>=2 and x['strong'] for x in batch),
                 matched_screen=sum(x['matched_questions']>=1 and x['screen'] for x in batch),
                 strong_ci=ci(primary,k),screen_ci=ci(any_b,k),unknown_ci=ci(counts['unknown'],k),
                 scored=sum(n-x['missing'] for x in batch),usable_b=sum(x['usable_b'] for x in batch),
                 cost=sum(x['cost'] for x in batch),
                 mae=sum(abs(x['b']/n-b/n) for x in batch)/k if not c else None))
    per_question=[]
    for q in meta['bank']['selected']:
        subset=[x for x in rows if x['task']['case']==q]
        c=[x for x in subset if x['task']['role']=='C']
        per_question.append(dict(case=q,**comparisons(subset),c=len(c),rejected_c=sum(x['score'].get('pred')=='U' for x in c)))
    return dict(strata=strata,blocks=blocks,matrix=matrix,compare=comparisons(rows),changes=paired_changes(rows),
                question_stats=per_question,model_field_mismatches=mismatch,
                used=sum(r['score'].get('pred','?')!='?' for r in rows))

def original(path):
    if not (path/'seal.json').exists():raise ValueError('等待采样结束')
    verify(path,identity()[1])
    if read(path/'state.json')['status']!='finished':raise ValueError('该轮已中止')
    meta=read(path/'meta.json')
    if meta['plan'] not in ('blind','monitor'):raise ValueError('请选择概率检测批次')
    calibration.cache_clear()
    if digest(calibration(meta['reference']))!=meta['bank_hash']:raise ValueError('参考批次校验不一致')
    rows=[e['record'] for e in entries(path)]
    return meta,rows,reveal(meta,rows)

def background(control):
    from lab import folder
    from trial import DESIGN
    import screening
    p=folder(control)
    m,rows,z=original(p)
    if m['plan']!='blind' or m['design']!=list(map(list,DESIGN)):
        raise ValueError('请选择完整盲测作为对照')
    bg=screening.controls(rows,z['blocks'])
    return m,rows,z,screening.lock(control,read(p/'seal.json')['seal']['head'],bg)

def evaluate_path(path):
    import screening
    from trial import DESIGN
    meta,rows,result=original(path)
    if meta.get('secondary'):
        lock=meta['secondary']
        cm,cr,cz,l=background(lock['control'])
        if l!=lock or meta['bank_hash']!=cm['bank_hash']:
            raise ValueError('二次判别规则或对照不一致')
        result['secondary']=screening.review(rows,result,cr,cz['blocks'],'prospective')
        result['secondary']['control']=l['control']
    elif meta['plan']=='blind' and meta['design']==list(map(list,DESIGN)):
        result['secondary']=screening.review(rows,result,rows,result['blocks'],'retrospective')
    return result

