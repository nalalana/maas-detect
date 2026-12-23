"""Command line runner. Scheduling is finite, opt-in and budgeted across rounds."""
from __future__ import annotations
import argparse, re, os, json, sys, time, random, socket, io, zipfile, hashlib
from contextlib import contextmanager
from core import (channels,secret,HOME,RESULTS,PRIVATE,read,entries,verify,count,identity,
                  API,canonical,digest,PRESETS)
from sampling import run,bank,matched,fingerprint
from probes import questions,paired,precision,reasoning,meter,context,output_limits,output_meter
PLANS={'quick':.13,'fingerprint':.06,'matched':.04,'bank':.04,'meter':.14,'context':.77,
       'capacity':.44,'reason':.12,'all':1.50,'retest':.32,'echo':.026}
def limits(preset):
    if preset=='tier':return dict(PLANS,quick=.24,fingerprint=.11,meter=.23,context=1.55,capacity=.68,all=2.)
    return PLANS
def folder(rid):
    if not re.fullmatch(r'\d{8}-\d{6}-[0-9a-f]{6}',rid):raise ValueError('编号不正确')
    path=RESULTS/rid
    if not path.is_dir() or path.resolve().parent!=RESULTS.resolve():raise ValueError('未找到批次')
    return path

def replay(path,profiles,seq=None,expand=True):
    from analysis import anomalies
    verify(path,identity()[1])
    meta=read(path/'meta.json')
    rows=[e['record'] for e in entries(path)]
    if seq:
        selected=[r for r in rows if r['seq']==seq]
    else:
        cases={(r['task']['kind'],r['task']['case']) for r in rows if anomalies(r)}
        selected=[r for r in rows if (r['task']['kind'],r['task']['case']) in cases]
    for r in selected:
        role=r['task']['role']
        orig=meta['channels'][role]
        if not meta.get('custom') and orig['url']==API and role in 'TABRDQC' and orig['model'] in {*DEFAULT_AGICTO,'qwen3-30b-a3b-instruct-2507','qwen3-235b-a22b-instruct-2507'}:
            profiles[role]=dict(orig,key='agicto.key')
        if role not in profiles or any(meta['channels'][role][k]!=profiles[role][k] for k in ('url','model','encoding')):
            raise ValueError('复测需使用原批次地址、模型与分词器配置')
    truncated={(r['task']['kind'],r['task']['case']) for r in selected if r['finish']=='length'}
    out=[]
    for r in selected:
        t=dict(r['task'],prompt=r['request']['messages'][0]['content'],retest=r['seq'])
        if expand and t['kind'] not in ('route','choice') and (t['kind'],t['case']) in truncated:
            t['cap']=max(t['cap'],min(t['cap']*3,6400))
            t['previous_cap']=r['task']['cap']
        out.append(t)
    return out

def batch(plan,profiles,custom=False,parent='',seq=None,expand=True):
    if plan=='retest':return replay(folder(parent),profiles,seq,expand)
    if plan=='fingerprint':return fingerprint()
    if plan=='matched':
        if profiles['D']['model']!='mimo-v2.6-flash':raise ValueError('该公开题组要求指定 MiMo 型号')
        return matched()
    if plan=='bank':return bank()
    if plan=='reason':return reasoning()
    if plan=='echo':
        if any(profiles[r]['encoding']!='o200k_base' for r in 'TR'):raise ValueError('回显核验需要 o200k_base')
        return output_meter()
    if plan=='quick':tasks=meter()+paired(list(questions())[8:10])
    elif plan=='context':tasks=context()
    elif plan=='meter':tasks=meter()
    elif plan in ('capacity','all'):
        tasks=meter()+paired(questions())+reasoning()+precision()+output_limits()
    else:raise ValueError('没有该方案')
    if plan=='all':tasks+=context()
    if custom:
        for t in tasks:
            if t['role']=='B':t['role']='A'
    if plan=='all':tasks+=fingerprint()+bank()
    return tasks

def reserve(tasks,profiles):
    value=0
    for task in tasks:
        c=profiles[task['role']]
        if task['kind'] in ('meter','context') and c['encoding']!='o200k_base':
            raise ValueError('定长题组要求目标和对照都使用 o200k_base；请单独运行指纹或推理检测')
        tokens=count(task['prompt'],c['encoding'])
        n=tokens if tokens is not None else len(task['prompt'].encode())
        value+=((n*1.07+80)*c['input']+task['cap']*c['output'])*1.08/1e6
    return value

@contextmanager
def locked():
    # A local OS lock is automatically released on exit, including crashes.
    import msvcrt
    with (HOME/'runtime/runner.lock').open('a+b') as fh:
        fh.seek(0)
        try:msvcrt.locking(fh.fileno(),msvcrt.LK_NBLCK,1)
        except OSError:raise RuntimeError('已有任务在运行')
        try:yield
        finally:
            fh.seek(0)
            msvcrt.locking(fh.fileno(),msvcrt.LK_UNLCK,1)

DEFAULT_AGICTO={v for p in PRESETS.values() for v in p.values()}
def launch(plan,cap=None,custom=False,parent='',seq=None,expand=True,workers=3,rounds=1,interval=60,preset='default'):
    limit=limits(preset)[plan] if cap is None else cap
    if not 0<limit<=2 or not 1<=rounds<=48 or not 1<=workers<=4 or not 1<=interval<=1440:raise ValueError('预算或轮次超出范围')
    profiles=channels(custom,preset)
    with locked():
        reserved=0.
        for i in range(rounds):
            tasks=batch(plan,profiles,custom,parent,seq,expand)
            if not tasks:raise ValueError('没有符合条件的请求')
            estimate=reserve(tasks,profiles)
            if estimate>limit-reserved:
                raise ValueError('剩余限额不足，本轮未发送。预计需预留约 ¥%.4f'%estimate)
            j=run(plan,tasks,profiles,limit-reserved,workers,parent=parent or None,round=i+1,rounds=rounds,preset=preset,custom=custom)
            print('verified',verify(j.dir,identity()[1]),flush=True)
            reserved+=j.reserved
            if read(j.dir/'state.json')['status']!='finished':break
            if i+1<rounds:
                delay=interval*60*random.SystemRandom().uniform(.8,1.2)
                print('下轮间隔秒数',round(delay),flush=True)
                time.sleep(delay)
    return j.rid

def bundle(path):
    verify(path,identity()[1])
    bio=io.BytesIO()
    with zipfile.ZipFile(bio,'w',zipfile.ZIP_DEFLATED) as z:
        for f in ['meta.json','state.json','events.jsonl','seal.json']:
            z.write(path/f,f)
    return bio.getvalue()

def main():
    a=argparse.ArgumentParser(description='MaaS 黑盒核验')
    a.add_argument('action',choices=[*PLANS,'verify','serve','plan','bundle','bill'])
    a.add_argument('--port',type=int,default=8765)
    a.add_argument('--budget',type=float)
    a.add_argument('--custom',action='store_true')
    a.add_argument('--preset',choices=list(PRESETS),default='default')
    a.add_argument('--parent',default='')
    a.add_argument('--seq',type=int)
    a.add_argument('--unchanged',action='store_true')
    a.add_argument('--rounds',type=int,default=1)
    a.add_argument('--interval',type=float,default=60)
    a.add_argument('--workers',type=int,default=3)
    a.add_argument('--csv')
    args=a.parse_args()
    if args.action=='serve':
        from server import serve
        serve(args.port)
    elif args.action=='verify':
        key=identity()[1]
        paths=[folder(args.parent)] if args.parent else sorted(RESULTS.glob('2*'))
        for p in paths:print(p.name,verify(p,key))
        print('本机公钥',key)
    elif args.action=='bundle':
        p=folder(args.parent)
        (RESULTS/(p.name+'.zip')).write_bytes(bundle(p))
    elif args.action=='bill':
        from billing import reconcile
        print(json.dumps(reconcile(args.csv),ensure_ascii=False,indent=2))
    elif args.action=='plan':
        c=channels(args.custom,args.preset)
        for k in PLANS:
            if k=='retest':continue
            try:
                t=batch(k,c,args.custom)
                print(k,len(t),'¥%.4f'%reserve(t,c))
            except ValueError as ex:print(k,str(ex))
    else:launch(args.action,args.budget,args.custom,args.parent,args.seq,not args.unchanged,args.workers,args.rounds,args.interval,args.preset)
if __name__=='__main__':main()

