"""Real routing trials. A and B supply references. C is held out until evaluation."""
from __future__ import annotations
from core import identity, verify, read, entries, digest, channels, PRIVATE
from sampling import run, fingerprint
import secrets, random
from functools import lru_cache
from pathlib import Path
import blind
import hashlib
SAMPLE_PARAMS={'logprobs':True, 'top_logprobs':5}
RANDOM=random.SystemRandom()

def profiles():
    p=channels(preset='tier')
    return dict(A=p['A'],B=p['B'],C=channels()['B'])

def references():
    tasks=[]
    for t in fingerprint(6):
        if t['role']=='T':continue
        t['params'].update(SAMPLE_PARAMS)
        tasks.append(t)
    return tasks

def live_channels(roles,preset,custom):
    if custom:
        import json
        raw=json.loads((PRIVATE/'targets.json').read_text('utf-8-sig'))
        if not set(roles).issubset(raw):
            raise ValueError('自定义检测需要显式配置角色 '+', '.join(roles))
    p=channels(custom=custom,preset=preset)
    return {r:p[r] for r in roles}

def calibrate(custom=False):
    from lab import locked,reserve
    with locked():
        tasks=references()
        p=live_channels('AB','tier',custom)
        if all(p['A'][k]==p['B'][k] for k in ('url','model')):
            raise ValueError('请选择可区分的两个参考来源')
        if reserve(tasks,p)>.06:raise ValueError('参考采样超出预留')
        j=run('calibrate',tasks,p,.06,workers=4,method='choice-probabilities-v1',custom=custom)
        print('verified',verify(j.dir,identity()[1]))
        return j.rid

def monitor(ref,n=20,preset='tier',custom=False,budget=None,control=''):
    """Apply the frozen reference to a separate live T endpoint, without reading its identity in decide()."""
    from lab import locked,reserve
    if n not in (20,100):raise ValueError('支持每轮 20 或 100 条')
    with locked():
        calibration.cache_clear()
        b=calibration(ref)
        secondary={}
        if control:
            from evaluation import background
            m,_,_,lock=background(control)
            if m['bank_hash']!=digest(b):raise ValueError('参考与对照不匹配')
            secondary['secondary']=lock
        p=live_channels('T',preset,custom)
        template={t['case']:t for t in references() if t['case'] in b['selected']}
        tasks=[]
        block=secrets.token_hex(6)
        for slot,q in enumerate((b['selected']*n)[:n]):
            t=dict(template[q],role='T',kind='route',block=block,slot=slot,reference_run=ref)
            t.pop('repeat',None)
            tasks.append(t)
        RANDOM.shuffle(tasks)
        cap=.02 if n==20 else .08
        if budget is not None:
            if not 0<budget<=cap:raise ValueError('预算需落在检测预留范围内')
            cap=budget
        if reserve(tasks,p)>cap:raise ValueError('超过单轮检测预留金额')
        j=run('monitor',tasks,p,cap,workers=3,bank=b,reference=ref,bank_hash=digest(b),
              rules_hash=rules_hash(),method=blind.VERSION,custom=custom,preset=preset,**secondary)
        print('verified',verify(j.dir,identity()[1]))
        return j.rid

def launch_trial(action,ref='',preset='tier',custom=False,control=''):
    if action=='calibrate':return calibrate(custom)
    if action=='blind':return experiment(ref)
    if action=='short':return experiment(ref,.04,True)
    if action in ('monitor','monitor100'):return monitor(ref,20 if action=='monitor' else 100,preset,custom,control=control)
    if action=='challenge':return experiment(ref,.009,control=control)
    raise ValueError('未知方案')

def main():
    import argparse,json
    from lab import folder
    from evaluation import evaluate_path
    ap=argparse.ArgumentParser(description='真实路由试验与未知行为检测')
    ap.add_argument('action',choices=['calibrate','short','blind','challenge','monitor','monitor100','evaluate'])
    ap.add_argument('--control',default='',help='双信号判别使用的完整盲测批次编号')
    ap.add_argument('--ref',default='',help='参考批次编号。evaluate 时填写待核对的盲测批次编号')
    ap.add_argument('--preset',choices=['tier','default','reverse'],default='tier')
    ap.add_argument('--custom',action='store_true',help='使用 targets.json 指定的 A、B 采集参考，或检测指定的 T')
    args=ap.parse_args()
    if args.action=='evaluate':
        print(json.dumps(evaluate_path(folder(args.ref)),ensure_ascii=False,indent=2))
    elif args.custom and args.action not in ('calibrate','monitor','monitor100'):
        ap.error('自定义端点适用于 calibrate、monitor 或 monitor100')
    elif args.action=='challenge' and not args.control:ap.error('请用 --control 指定完整盲测')
    else:print(launch_trial(args.action,args.ref,args.preset,args.custom,args.control))

def rules_hash():
    return hashlib.sha256(Path(blind.__file__).read_bytes().replace(b'\r\n',b'\n')).hexdigest()

def observation(row):
    return blind.observe(row['task']['case'],row['answer'],row['response']['choices'][0].get('logprobs'))

def signature(row):
    return digest({k:v for k,v in row['request'].items() if k!='model'})

@lru_cache(maxsize=12)
def calibration(ref):
    from lab import folder
    path=folder(ref)
    meta=read(path/'meta.json')
    if meta['plan']!='calibrate' or read(path/'state.json')['status']!='finished':raise ValueError('参考批次不完整')
    verify(path,identity()[1])
    data=[]
    hashes={}
    for e in entries(path):
        row=e['record']
        t=row['task']
        if not row['ok']:continue
        if hashes.setdefault(t['case'],signature(row))!=signature(row):raise ValueError('参考题参数不符')
        data.append((t['role'],observation(row)))
    b=blind.train(data)
    b['hashes']=hashes
    b['sources']={role:{field:meta['channels'][role][field] for field in ('url','model')} for role in 'AB'}
    b['ref_head']=read(path/'seal.json')['seal']['head']
    return b

def classify_row(row):
    ref=row['task']['reference_run']
    b=calibration(ref)
    if signature(row)!=b['hashes'][row['task']['case']]:raise ValueError('检测题与参考题不一致')
    return blind.decide(b,observation(row))

# Each block is routed to real models. Exactly k target slots per block are assigned
# to B or to a held-out third label. No replay, substitution, or editing of replies.
DESIGN=[(20,0,0,5),(20,1,0,5),(20,2,0,5),(20,4,0,5),(20,10,0,5),
        (20,20,0,5),(20,0,20,5),(20,0,2,3),(100,0,0,2),(100,1,0,2)]
SMALL=[(20,0,0,1),(20,2,0,1),(20,20,0,1),(20,0,20,1)]

def assignment(t):
    return [t['block'],t['slot'],t['role'],t['case']]

def routing(ref,small=False,design=None):
    b=calibration(ref)
    template={t['case']:t for t in references() if t['case'] in b['selected']}
    tasks=[]
    for n,count_b,count_c,reps in (design or (SMALL if small else DESIGN)):
        for _ in range(reps):
            block=secrets.token_hex(6)
            roles=list('B'*count_b+'C'*count_c+'A'*(n-count_b-count_c))
            questions=(list(b['selected'])*n)[:n]
            RANDOM.shuffle(roles)
            RANDOM.shuffle(questions)
            for slot,(q,role) in enumerate(zip(questions,roles)):
                t=dict(template[q],role=role,kind='route',block=block,slot=slot,reference_run=ref)
                t.pop('repeat',None)
                tasks.append(t)
    RANDOM.shuffle(tasks)
    return tasks

def experiment(ref,cap=.44,small=False,control=''):
    from lab import locked,reserve
    with locked():
        calibration.cache_clear()
        b=calibration(ref)
        extra={}
        design=SMALL if small else DESIGN
        if control:
            from evaluation import background
            from screening import CHALLENGE
            m,_,_,lock=background(control)
            if m['bank_hash']!=digest(b):raise ValueError('参考与对照不匹配')
            extra['secondary']=lock
            design=CHALLENGE
        tasks=routing(ref,design=design)
        p=profiles()
        if any(b['sources'][role]!=dict(url=p[role]['url'],model=p[role]['model']) for role in 'AB'):
            raise ValueError('检测型号与参考不一致')
        if reserve(tasks,p)>cap:raise ValueError('预留额不足，未发送请求')
        j=run('blind',tasks,p,cap,workers=4,reference=ref,bank_hash=digest(b),rules_hash=rules_hash(),
              design=design,assigned_hash=digest(sorted(map(assignment,tasks))),
              bank=b,method=blind.VERSION,**extra)
        print('verified',verify(j.dir,identity()[1]))
        return j.rid

if __name__=='__main__':main()


