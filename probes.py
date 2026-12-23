"""Black-box tasks. Benchmark keys and unit tests are never sent to the provider."""
from __future__ import annotations
import ast, gzip, json, re, math, operator, hashlib, secrets
from functools import lru_cache
from decimal import Decimal
from core import HOME, EXT, count, codec, channels
from sampling import rng, probe

def functions(path,sha,names):
    # Extract reviewed, pure functions from pinned GitHub files, without their framework imports.
    source=path.read_bytes().replace(b'\r\n',b'\n')
    if hashlib.sha256(source).hexdigest()!=sha:raise ValueError('上游文件校验失败 ' + path.name)
    tree=ast.parse(source)
    parts=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name in names]
    for n in parts:n.decorator_list=[]
    ns={'re':re}
    exec(compile(ast.Module(body=parts,type_ignores=[]),str(path),'exec'),ns)
    return [ns[x] for x in names]
gsm_ref,gsm_out=functions(HOME/'vendor/opencompass/gsm8k.py','10739f91c396945ab5b231778837f8373aa213b466beb628796b9ec06e5b43c4',['gsm8k_dataset_postprocess','gsm8k_postprocess'])
ruler_match,=functions(EXT/'RULER/scripts/eval/synthetic/constants.py','6740467c17b8dc06b6b30f4f97e54ce8de81db0dd879f1538d0b6b5727f4bd5f',['string_match_all'])
def template():
    p=EXT/'RULER/scripts/data/synthetic/constants.py'
    tree=ast.parse(p.read_bytes())
    return next(ast.literal_eval(n.value) for n in tree.body if isinstance(n,ast.Assign) and n.targets[0].id=='TASKS')
RULER=template()

OPS={ast.Add:operator.add,ast.Sub:operator.sub,ast.Mult:operator.mul,ast.Div:operator.truediv,
     ast.FloorDiv:operator.floordiv,ast.Mod:operator.mod,ast.Pow:operator.pow,
     ast.Eq:operator.eq,ast.NotEq:operator.ne,ast.Lt:operator.lt,ast.Gt:operator.gt,ast.GtE:operator.ge,ast.LtE:operator.le}
def expression(node,env):
    # Numeric AST interpreter. No eval, imports, user-defined calls, attribute access, loops or IO.
    val=lambda n:expression(n,env)
    if isinstance(node,ast.Constant):v=node.value
    elif isinstance(node,ast.Name):v=env[node.id]
    elif isinstance(node,ast.UnaryOp) and type(node.op) in [ast.USub,ast.UAdd,ast.Not]:
        v={ast.USub:operator.neg,ast.UAdd:operator.pos,ast.Not:operator.not_}[type(node.op)](val(node.operand))
    elif isinstance(node,ast.BinOp):
        a,b=val(node.left),val(node.right)
        if isinstance(node.op,ast.Pow) and (type(b)!=int or not 0<=b<=6):raise ValueError
        v=OPS[type(node.op)](a,b)
    elif isinstance(node,ast.Call) and isinstance(node.func,ast.Name) and node.func.id=='abs' and len(node.args)==1 and not node.keywords:
        v=abs(val(node.args[0]))
    elif isinstance(node,ast.Compare) and len(node.ops)==1:v=OPS[type(node.ops[0])](val(node.left),val(node.comparators[0]))
    elif isinstance(node,ast.BoolOp):
        v=(all if isinstance(node.op,ast.And) else any)(val(i) for i in node.values)
    elif isinstance(node,ast.IfExp):v=val(node.body) if val(node.test) else val(node.orelse)
    else:raise ValueError
    if type(v) not in (bool,int,float) or not abs(v)<=10**18:raise ValueError
    return v
def code_score(t,answer):
    cases=t['expected']
    try:
        text=answer.strip()
        if text.startswith('~~~') or text.startswith(chr(96)*3):text='\n'.join(text.splitlines()[1:-1])
        text=re.sub(r'^return\s+','',text.strip())
        if len(text)>720:raise ValueError
        node=ast.parse(text,mode='eval').body
        if len(list(ast.walk(node)))>110:raise ValueError
        answers=[expression(node,dict(zip(t['variables'],args))) for args,_ in cases]
        hits=sum((type(out)==bool)==(type(key)==bool) and out==key for out,(_,key) in zip(answers,cases))
        return {'pass':hits==len(cases),'passed':hits,'total':len(cases),'values':answers}
    except (ValueError,KeyError,SyntaxError,ArithmeticError,TypeError,RecursionError):
        return {'pass':False,'passed':0,'total':len(cases),'format_error':True}

@lru_cache(None)
def gsm():
    return [json.loads(line) for line in (EXT/'grade-school-math/grade_school_math/data/test.jsonl').read_text('utf8').splitlines()]
def program_tasks():
    with gzip.open(EXT/'human-eval/data/HumanEval.jsonl.gz') as source:
        for line in source:
            item=json.loads(line)
            if int(item['task_id'].split('/')[-1]) not in (41,45,60,97,138,157):continue
            tests=[]
            for n in ast.walk(ast.parse(item['test'])):
                if isinstance(n,ast.Assert):
                    comp=n.test
                    assert isinstance(comp.ops[0],ast.Eq) and comp.left.func.id=='candidate'
                    tests.append([[ast.literal_eval(x) for x in comp.left.args], ast.literal_eval(comp.comparators[0])])
            func=next(x for x in ast.parse(item['prompt']).body if isinstance(x,ast.FunctionDef))
            args=[a.arg for a in func.args.args]
            yield probe('T','code',item['task_id'],item['prompt']+
                '\nGive only a single Python numeric or boolean expression for the return value using the parameters. Allowed: arithmetic, abs(x), comparisons, and/or/not, conditional expression. No calls except abs, no loops, no markdown, no return keyword.',150,tests,variables=args)

def questions():
    batch=[]
    for i in rng.sample(range(len(gsm())),8):
        q=gsm()[i]
        batch.append(probe('T','math','GSM8K/'+str(i),q['question']+'\nSolve the problem. End your answer with the final number.',320,gsm_ref(q['answer'])))
    for i in range(4):
        a,b,c,d=rng.sample(range(13,230),4)
        batch.append(probe('T','math','arithmetic-'+str(i+1),f'仓库有 {a} 箱，每箱 {b} 件，收到 {c} 件后平均分给 {d} 家分店。每家最多分到多少整件？只给出一个整数。',80,str((a*b+c)//d)))
        tag=secrets.token_hex(3)
        batch.append(probe('T','instruction','constraints-'+str(i+1),
              f'只输出一行紧凑 JSON，键按顺序为 id、items、valid。id 的值是字符串 {tag.upper()} 的小写形式。items 是将 {a},{b},{c},{d} 去掉最小值后降序排列的数值数组。valid 为布尔真。不能有任何空白、注释或代码围栏。',
              110,dict(id=tag,items=sorted([a,b,c,d],reverse=True)[:3],valid=True)))
    batch+=list(program_tasks())
    return batch

def paired(batch,roles='TB'):
    tasks=[]
    for item in batch:
        both=[dict(item,role=r,params={'temperature':0}) for r in roles]
        rng.shuffle(both)
        tasks+=both
    return tasks

def precision(reps=3):
    tasks=[]
    for i in range(6):
        v=rng.randint(110000000,985000000)
        opts=rng.sample([v-10,v,v+1,v+2],4)
        ans='ABCD'[opts.index(v+2)]
        q='Which exact decimal is greatest? '+ ' '.join(f'{a} 0.{x:09d}' for a,x in zip('ABCD',opts))+'. Only output the letter.'
        for j in range(reps):
            for r in 'TB':
                tasks.append(probe(r,'precision','decimal-'+str(i+1),q,8,ans,repeat=j+1,params={'temperature':0.65}))
    rng.shuffle(tasks)
    return tasks
def reasoning(n=8):
    tasks=[]
    for i in rng.sample(range(len(gsm())),n):
        q=gsm()[i]
        pair=[probe('R','reason','GSM8K/'+str(i),q['question']+'\nReturn only the final numerical answer.',1600,gsm_ref(q['answer']),
                    effort=effort,params={'reasoning_effort':effort}) for effort in ['low','high']]
        rng.shuffle(pair)
        tasks+=pair
    return tasks

def fit(prefix,unit,suffix,size,enc):
    # Adjust tokenized filler only. Recount after assembly to account for token boundaries.
    if enc!='o200k_base':raise ValueError('精确填充任务要求 o200k_base 分词器')
    tokenizer=codec(enc)
    n=max(0,size-count(prefix+suffix,enc))
    ids=tokenizer.encode_ordinary(unit*(2*n//max(1,count(unit,enc))+5))
    for _ in range(8):
        filler=tokenizer.decode(ids[:n],errors='ignore')
        text=prefix+filler+suffix
        delta=size-count(text,enc)
        if delta==0:return text
        if abs(delta)<=5:
            for back in range(12):
                t=prefix+tokenizer.decode(ids[:max(0,n-back)],errors='ignore')
                gap=size-count(t+suffix,enc)
                if gap>=0 and count(t+' x'*gap+suffix,enc)==size:return t+' x'*gap+suffix
        n+=delta
    raise ValueError('分词长度不符合要求')

def meter(enc='o200k_base'):
    batch=[]
    for lang,unit in [('简中','春水沿着石桥流向下游，岸边有一排柳树。'),('英文',' Blue clouds drift over the valley. One small bird flies home.'),('代码','\nlet width = 38 + 7; const size = width * 2;')]:
        for size in [1000,2000,4000,8000]:
            marker=secrets.token_hex(4)
            q=fit('Read the text between the lines.\n---\n',unit,'\n---\nReply with exactly this string and nothing else: '+marker,size,enc)
            batch.append(probe('T','meter',lang+'-'+str(size),q,32,marker,lang=lang,size=size))
    rng.shuffle(batch)
    return paired(batch)
def context(enc='o200k_base',levels=(4,8,16,32,64,96,128)):
    # NVIDIA RULER, multi-value NIAH. Keep spare capacity for the chat framing and reply.
    tasks=[]
    for k in levels:
        size=k*1024 if k!=128 else 127800
        key='ledger-'+secrets.token_hex(3)
        answers=rng.sample(range(1000000,9999999),3)
        ans=list(map(str,answers))
        q=RULER['niah']['template'].format(type_needle_v='numbers',context='|CUT|',query=key)
        pre,post=q.split('|CUT|')
        post+='\nGive only the numbers, separated by commas.'
        unit='The grass is green. The sky is blue. The sun is yellow. Here we go. There and back again. '
        loc=[]
        for i,ratio in enumerate([rng.uniform(.06,.14),rng.uniform(.44,.55),rng.uniform(.86,.94)]):
            pre=fit(pre,unit,'\n',int(size*ratio),enc)
            loc.append(round(100*count(pre,enc)/size,2))
            pre+=f'One of the special magic numbers for {key} is: {ans[i]}.\n'
        text=fit(pre,unit,post,size,enc)
        tasks.append(probe('T','context',str(k)+'K',text,96,ans,size=size,positions=loc))
    return paired(tasks)

def output_meter():
    # Deliberately use many different reply lengths. Fit against the actual visible reply,
    # never the number of tokens requested in the prompt.
    enc=codec('o200k_base')
    words='river hill apple sky stone rock green red blue yellow house cat dog night bird road sun lake forest'.split()
    tasks=[]
    for size in (2,4,8,16,32,64,128,256):
        raw=' '.join(rng.choices(words,k=400))
        text=enc.decode(enc.encode_ordinary(raw)[:size])
        if count(text,'o200k_base')!=size:raise ValueError('回显文本分词不一致')
        prompt='Copy the entire text between tags exactly. Reply with only the text, without the tags.\n<text>'+text+'</text>'
        for role in ('R','T'):
            tasks.append(probe(role,'echo','echo-'+str(size),prompt,
                               size+(460 if role=='R' else 32),text,size=size,
                               params={'reasoning_effort':'low'} if role=='R' else {'temperature':0}))
    rng.shuffle(tasks)
    return tasks

def output_limits():
    tasks=[]
    for n,budget in [(64,320),(256,1152),(768,3328),(1536,6656)]:
        start=rng.randrange(11,85)
        q=f'Write the consecutive integers from {start} to {start+n-1} inclusive, exactly {n} elements, in order, as a single JSON array. Do not skip any numbers. Do not use ellipses, markdown or comments. No spaces.'
        tasks.append(probe('T','output','array-'+str(n),q,budget,[start,n]))
    return paired(tasks)

def evaluate(t,r):
    text=r['answer'].strip()
    kind=t['kind']
    key=t['expected']
    if kind=='code':return code_score(t,text)
    if kind in ('math','reason'):
        v=gsm_out(text)
        return {'pass':v!='NULL' and Decimal(v)==Decimal(key),'value':v}
    if kind=='instruction':
        return {'pass':text==json.dumps(key,separators=(',',':'))}
    if kind=='context':
        hits=[bool(re.search(r'(?<!\d)'+a+r'(?!\d)',text)) for a in key]
        return {'pass':all(hits),'hits':hits,'recall':ruler_match([text],[key])}
    if kind=='output':
        start,n=key
        length=0
        for i,s in enumerate(re.findall(r'-?\d+',text)):
            if i>=n or len(s)>9 or int(s)!=start+i:break
            length+=1
        try:complete=json.loads(text)==list(range(start,start+n))
        except (ValueError,RecursionError):complete=False
        return {'pass':complete,'prefix':length,'first_missing':length+1 if length<n else None,
                'truncated':r['finish']=='length','expected':n}
    if kind=='precision':return {'pass':text.upper()==key,'choice':text.upper() if re.fullmatch('[ABCD]',text.upper()) else '?'}
    return {'pass':text==key}

