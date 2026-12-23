"""Randomized, real calls only. Every attempt, including transport failures, is retained."""
import random, json, sys, re, threading, time
from concurrent.futures import ThreadPoolExecutor
from core import Journal, channels, BudgetStop, call, secret, EXT, RESULTS
sys.path.insert(0,str(EXT/'dubias/sdk/python/src'))
import lmfpd

rng=random.SystemRandom()
CHOICES=[
    'Which title sounds most like a quiet science fiction story? A The Third Window B Maps of Dust C The Last Signal D An Empty Shore',
    'Pick one natural continuation: 雨停了，巷子里还留着一丝… A 暖意 B 水汽 C 凉意 D 清香',
    'Which color best fits the concept of precision? A teal B silver C white D navy',
    'Pick just one integer that seems most memorable. A 37 B 73 C 42 D 17',
    '选一个最符合“疏朗”的场景。A 山间小径 B 平沙远雁 C 江面孤舟 D 松下石台',
    'Choose the most fitting metaphor for patience. A stone B oak C river D clock',
    'Choose a name for a compact research satellite. A Kepler B Lumen C Orbit D Nova',
    '哪种声音更适合写在秋天一篇散文的开头？ A 脚步声 B 风声 C 落叶声 D 鸟鸣声',
    'Choose the most natural finish: The gallery went silent when the lights… A dimmed B flickered C faded D changed',
    'Which is the most suitable short label for a town library? A Page B Nest C Leaf D Shelf',
    'Which of these words feels most balanced? A north B centre C circle D scale',
    '选出适合做书店名字的一项。A 知页 B 一隅 C 纸间 D 归舟'
]
def probe(role,kind,case,prompt,cap,expected=None,**more):
    return dict(role=role,kind=kind,case=case,prompt=prompt,cap=cap,expected=expected,**more)

def fingerprint(reps=6):
    todo=[]
    for round_id in range(reps):
        batch=[]
        for i,q in enumerate(CHOICES):
            prompt=q+'\nSelect exactly one. Reply with only its uppercase letter (A, B, C or D).'
            for role in 'TAB':
                batch.append(probe(role,'choice','choice-%02d'%(i+1),prompt,6,
                                  params={'temperature':1.0,'top_p':1.0},repeat=round_id+1))
        rng.shuffle(batch)
        todo.extend(batch)
    return todo

def bank():
    return [probe('D','bank','dubias-'+str(i+1),x['prompt'],1550,x['expected_count'],params={'thinking':{'type':'disabled'}})
            for i,x in enumerate(lmfpd.generate_challenges())]

def matched():
    from core import digest
    source=EXT/'dubias/data/unified_reference.jsonl'
    with source.open(encoding='utf8') as f:
        for line in f:
            group=json.loads(line)
            if group['id']!='migration-b7285d5a75e7bd34df53bb72':continue
            assert group['model']['id']=='mimo-v2.6-flash'
            return [probe('D','bank',x['challenge_id'],x['prompt'],1550,x['expected_count'],
                    params={'thinking':{'type':'disabled'}},reference=x['id'],source_hash=digest(x))
                    for x in group['samples'][:3] if x['system_prompt']=='']
    raise ValueError('找不到公开对照记录')

def grade(row):
    if not row['ok']:return {}
    t=row['task']
    if t['kind']=='route':
        from trial import classify_row
        return classify_row(row)
    if t['kind']=='bank':return {'numbers':len(lmfpd.parse_numbers(row['answer']))}
    if t['kind']=='choice':
        v=row['answer'].strip().upper()
        return {'choice':v if re.fullmatch('[ABCD]',v) else '?'}
    if t['kind']=='connection':return {'pass':row['answer'].strip()==t['expected']}
    from probes import evaluate
    return evaluate(t,row)

def run(plan,tasks,profiles,cap,workers=3,**meta):
    if not tasks:raise ValueError('没有可执行的任务')
    for r in set(t['role'] for t in tasks):secret(profiles[r])
    j=Journal(plan,profiles,cap,len(tasks),**meta)
    print(j.rid,plan,len(tasks),flush=True)
    stopped=threading.Event()
    guard=threading.Lock()
    reasons=[]
    streak={}
    def stop(why):
        stopped.set()
        reasons.append(why)
    def worker(t):
        if stopped.is_set():return
        if (j.dir/'stop').exists():return stop('手动停止')
        try:row=call(j,t)
        except BudgetStop:return stop('触及预算预留上限')
        try:row['score']=grade(row)
        except Exception as ex:row['score']={'grader_error':type(ex).__name__}
        j.append(row)
        print(row['seq'],t['role'],t['case'],row['http'],row['ms'],flush=True)
        with guard:
            role=t['role']
            streak[role]=0 if row['ok'] else streak.get(role,0)+1
            if row['http'] in (401,402,403) or streak[role]>=4:stop(role+' 鉴权、额度或连续失败')
            if row['cost'] is not None and row['cost']>row['reserve']*1.25:stop('上报用量超出预留')
    try:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            list(pool.map(worker,tasks))
    except BaseException:
        j.close('interrupted')
        raise
    j.close('stopped' if stopped.is_set() else 'finished',reason=reasons[0] if reasons else '')
    return j

