"""Optional billable sampling with frozen references. Plan is offline and never routes requests."""
from __future__ import annotations
import secrets, json, argparse, hashlib
from pathlib import Path
from core import digest,identity,verify,read,channels
from sampling import run, fingerprint
from trial import references,profiles,live_channels
from lab import reserve,locked
from vault import verified
import openfinger as fp
from recheck import forms,native_reference
from sources import discover

RNG=secrets.SystemRandom()
SIZES=(20,72,100,300,500)
RATES=(.005,.01,.02,.05,.10)
MODES=('watch','plain','lottery')

def version():
    root=Path(__file__).parent
    return digest({p:hashlib.sha256((root/p).read_bytes().replace(b'\r\n',b'\n')).hexdigest()
                   for p in ('openfinger.py','rare_signals.py','recheck.py')})

def public_plan(kind,n=100,prob=.01,preset='tier',custom=False):
    if kind not in MODES or type(n)!=int or n not in SIZES:raise ValueError('抽样方案无效')
    if kind=='lottery' and (prob not in RATES or custom):raise ValueError('只支持列出的同网关随机路由比例')
    if kind=='plain' and n<72:raise ValueError('纯文本检测请至少请求 72 次')
    data=verified()
    sources=discover(data)
    if kind=='plain':
        if not sources.plain:
            raise ValueError('缺少纯文本参考。先在新建检测中选择三组行为采样和 tier 组合，或使用 lab.py fingerprint --preset tier。')
        src=data[sources.plain]
        native_reference(src)
        columns={t['case']:t for t in fingerprint(1) if t['role']=='A'}
        order=sorted(columns)
        references_used={src.id:src.head}
    else:
        if not sources.base:
            raise ValueError('缺少完整概率对照。请先在概率盲测页完成参考采样和完整盲测。')
        base=data[sources.base]
        src=data[sources.controls[base.id]]
        columns={t['case']:t for t in references() if t['role']=='A'}
        order=base.meta['bank']['selected']
        references_used={src.id:src.head,base.id:base.head}
    expected=forms(src.rows)
    pool=profiles() if kind=='lottery' else live_channels('T',preset,custom)
    if kind=='lottery':
        for k in 'AB':
            if {f:v for f,v in pool[k].items() if f!='key'}!=base.meta['channels'][k]:
                raise ValueError('实验用的 A、B 组合与参考渠道不匹配')
        pool={k:pool[k] for k in 'AB'}
    tasks=[]
    for i in range(n):
        q=order[i%len(order)]
        task=dict(columns[q],kind='choice',slot=i,role='T')
        task.pop('repeat',None)
        check=dict(messages=[dict(role='user',content=task['prompt'])],stream=False,
                   max_tokens=task['cap'],**task['params'])
        if digest(check)!=expected[q]:raise ValueError('采样参数与原始参考不符')
        tasks.append(task)
    # Per-request maximum, independent of any random draws. No fake response or assignment is built here.
    bound=sum(max(reserve([dict(t,role=k)],pool) for k in pool) for t in tasks)
    preview=dict(plan=kind,n=n,prob=prob if kind=='lottery' else None,
                 upper=round(bound+0.000001,6),questions=len(order),cost=0,
                 reference=src.id,control=None if kind=='plain' else base.id,
                 anchors=references_used,models={k:p['model'] for k,p in pool.items()})
    return preview,tasks,pool

def assignment(t):return [t['block'],t['slot'],t['case'],t['role']]

def collect(kind,n,prob,preset,custom,budget,anchors=None):
    if type(budget) not in (int,float) or not 0<budget<=2:raise ValueError('需明确设置本轮费用上限')
    with locked():
        preview,tasks,pool=public_plan(kind,n,prob,preset,custom)
        if anchors is not None and anchors!=preview['anchors']:raise ValueError('参考批次已变化，请重新预检')
        if preview['upper']>budget:raise ValueError('预算不足，未发送任何请求')
        # Each draw routes exactly one NEW call. No conditioning on counts or model responses.
        block=secrets.token_hex(8)
        for t in tasks:
            t['block']=block
            if kind=='lottery':t['role']='B' if RNG.random()<prob else 'A'
        RNG.shuffle(tasks)
        extra=dict(reference=preview['reference'],control=preview['control']) if kind!='plain' else dict(text_ref=preview['reference'])
        h=digest(sorted(assignment(t) for t in tasks))
        j=run(kind,tasks,pool,budget,workers=3,custom=custom,preset=preset,algorithm=version(),
              method=fp.METHOD,assignment_hash=h,independent_rate=preview['prob'],
              anchors=preview['anchors'],**extra)
        verify(j.dir,identity()[1])
        return j.rid

def verify_plan(run):
    m=run.meta
    reads=run.rows
    if not m.get('algorithm'):raise ValueError('缺少采样时的检测版本')
    if m['planned']!=len(reads) or sorted(r['task']['slot'] for r in reads)!=list(range(m['planned'])):
        raise ValueError('抽样请求缺失或重复')
    if digest(sorted(assignment(r['task']) for r in reads))!=m['assignment_hash']:raise ValueError('分配记录不一致')
    if len({r['task']['block'] for r in reads})!=1:raise ValueError('分组不一致')
    for r in reads:
        role=r['task']['role']
        if role not in (('A','B') if m['plan']=='lottery' else ('T',)):raise ValueError('目标不一致')
        if r['request']['model']!=m['channels'][role]['model']:raise ValueError('任务与请求型号不一致')
        if m['plan']=='plain' and any(k in r['request'] for k in ('logprobs','top_logprobs')):
            raise ValueError('出现了不应发送的概率字段')

if __name__=='__main__':
    ap=argparse.ArgumentParser(description='默认仅做本地预算检查，start 会发送付费请求')
    ap.add_argument('kind',choices=MODES)
    ap.add_argument('action',nargs='?',choices=['plan','start'],default='plan')
    ap.add_argument('--n',type=int,choices=SIZES,default=100)
    ap.add_argument('--rate',type=float,choices=RATES,default=.01)
    ap.add_argument('--preset',default='tier',choices=('tier','default','reverse'))
    ap.add_argument('--custom',action='store_true')
    ap.add_argument('--budget',type=float)
    args=ap.parse_args()
    opts=(args.kind,args.n,args.rate,args.preset,args.custom)
    if args.action=='start':
        if args.budget is None:ap.error('start 需要 --budget')
        print(collect(*opts,args.budget))
    else:
        try:print(json.dumps(public_plan(*opts)[0],ensure_ascii=False,indent=2))
        except (FileNotFoundError,ValueError) as err:ap.error(str(err))
