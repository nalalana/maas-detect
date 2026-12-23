"""Real OpenAI-compatible chat calls. Credentials never enter the experiment records."""
from __future__ import annotations
from pathlib import Path
from datetime import datetime
from functools import lru_cache
import os, json, re, hashlib, secrets, time, threading, urllib.parse
import requests, tiktoken, tokenizers
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat, PrivateFormat, NoEncryption
from prepare import HOME, EXT, SOURCES

os.environ['TIKTOKEN_CACHE_DIR']=str(HOME/'models')
PRIVATE=HOME/'private'
RESULTS=HOME/'results'
API='https://api.agicto.cn/v1'
PRICES={
    'gpt-4.1-nano':(.7,2.8,'o200k_base'),
    'gpt-4.1-mini':(2.8,11.2,'o200k_base'),
    'gpt-4o-mini':(1.05,4.2,'o200k_base'),
    'gpt-5-nano':(.35,2.8,'o200k_base'),
    'qwen3-30b-a3b-instruct-2507':(.7,2.8,'qwen3'),
    'mimo-v2.6-flash':(1.,2.,None)
}
DEFAULTS={'T':'gpt-4.1-nano','A':'gpt-4.1-nano','B':'gpt-4o-mini','R':'gpt-5-nano','D':'mimo-v2.6-flash'}
PRESETS={'default':DEFAULTS,
         'tier':dict(DEFAULTS,T='gpt-4.1-mini',A='gpt-4.1-mini',B='gpt-4.1-nano'),
         'reverse':dict(DEFAULTS,T='gpt-4o-mini',A='gpt-4o-mini',B='gpt-4.1-nano')}
def channels(custom=False,preset='default'):
    profiles={}
    for role,m in PRESETS[preset].items():
        x,y,enc=PRICES[m]
        profiles[role]=dict(model=m,url=API,key='agicto.key',input=x,output=y,encoding=enc)
    if custom:
        settings=json.loads((PRIVATE/'targets.json').read_text('utf-8-sig'))
        for role,c in settings.items():
            if role not in profiles or set(c)!={'model','url','key','input','output','encoding'}:raise ValueError('配置项不正确')
            c['url']=c['url'].rstrip('/')
            u=urllib.parse.urlsplit(c['url'])
            if (u.scheme!='https' or not u.hostname or u.username or u.password or u.query or u.fragment
                 or not re.fullmatch(r'[a-z0-9_-]+\.key',c['key']) or c['key']=='signing.key'
                 or (c['key']=='agicto.key' and c['url']!=API)
                 or not re.fullmatch(r'[\w./:-]+',c['model']) or c['encoding'] not in ('o200k_base','qwen3',None)
                 or any(not 0<float(c[k])<10000 for k in ['input','output'])):
                raise ValueError('请核对上游域名、密钥文件名、分词器和单价')
            for f in ['input','output']:c[f]=float(c[f])
            profiles[role]=c
    for k,p in profiles.items():
        if len({v['url'] for v in profiles.values() if v['key']==p['key']})>1:
            raise ValueError('不同上游需使用独立 key 文件')
    return profiles

def secret(c):
    key=(PRIVATE/c['key']).read_text('utf-8-sig').strip()
    if not key or len(key)>512 or not key.isascii() or re.search(r'\s',key):raise ValueError('密钥格式无效')
    return key

def now():
    return datetime.now().astimezone().isoformat(timespec='milliseconds')
def canonical(d):
    return json.dumps(d,ensure_ascii=False,separators=(',',':'),sort_keys=True,allow_nan=False).encode()
def digest(d):
    return hashlib.sha256(canonical(d)).hexdigest()
def save(path,data):
    tmp=path.with_suffix('.new')
    tmp.write_bytes(canonical(data))
    os.replace(tmp,path)
def identity():
    k=PRIVATE/'signing.key'
    if not k.exists():
        sk=Ed25519PrivateKey.generate()
        with k.open('xb') as f:f.write(sk.private_bytes(Encoding.Raw,PrivateFormat.Raw,NoEncryption()))
    sk=Ed25519PrivateKey.from_private_bytes(k.read_bytes())
    pub=sk.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw).hex()
    return sk,pub

class Journal:
    def __init__(self,plan,channels,limit,count,**extra):
        self.sk,pub=identity()
        self.rid=datetime.now().strftime('%Y%m%d-%H%M%S-')+secrets.token_hex(3)
        self.dir=RESULTS/self.rid
        self.dir.mkdir()
        self.channels=channels
        self.prev='0'*64
        self.limit=limit
        self.reserved=0
        self.n=0
        self.lock=threading.Lock()
        self.meta=dict(id=self.rid,started=now(),plan=plan,cap=limit,planned=count,pub=pub,
             channels={k:{i:v for i,v in c.items() if i!='key'} for k,c in channels.items()},
             sources={k:v[0] for k,v in SOURCES.items()},**extra)
        save(self.dir/'meta.json',self.meta)
        self.prev=digest(self.meta)
        self.state('running')

    def state(self,status,**data):
        save(self.dir/'state.json',dict(status=status,n=self.n,updated=now(),reserved=round(self.reserved,7),**data))
    def reserve(self,c,n,cap):
        # Include message framing, rounding and a margin. No automatic HTTP retries.
        price=((n*1.07+80)*c['input']+cap*c['output'])*1.08/1e6
        with self.lock:
            if self.reserved+price>self.limit:raise BudgetStop
            self.reserved+=price
        return price
    def append(self,row):
        with self.lock:
            self.n+=1
            row.update(seq=self.n,prev=self.prev)
            h=digest(row)
            entry=dict(record=row,hash=h,sig=self.sk.sign(bytes.fromhex(h)).hex())
            with (self.dir/'events.jsonl').open('ab') as f:
                f.write(canonical(entry)+b'\n')
                f.flush()
                os.fsync(f.fileno())
            self.prev=h
            self.state('running')
    def close(self,status='finished',**data):
        self.state(status,**data)
        seal=dict(count=self.n,head=self.prev,manifest=digest(self.meta),state=digest(read(self.dir/'state.json')))
        save(self.dir/'seal.json',dict(seal=seal,sig=self.sk.sign(canonical(seal)).hex()))

class BudgetStop(Exception):pass
def read(p):return json.loads(p.read_bytes())
def entries(path):
    fpath=path/'events.jsonl'
    if not fpath.exists():return
    with fpath.open('rb') as f:
        for line in f:
            if line.endswith(b'\n'):yield json.loads(line)
            elif (path/'seal.json').exists():raise ValueError('文件不完整')
def verify(path,anchor=None):
    meta=read(path/'meta.json')
    if anchor is not None and meta['pub']!=anchor:raise ValueError('签名公钥不匹配')
    pk=Ed25519PublicKey.from_public_bytes(bytes.fromhex(meta['pub']))
    prev=digest(meta)
    i=0
    for i,e in enumerate(entries(path),1):
        r=e['record']
        if r['seq']!=i or r['prev']!=prev or digest(r)!=e['hash']:raise ValueError('证据链校验失败')
        pk.verify(bytes.fromhex(e['sig']),bytes.fromhex(e['hash']))
        prev=e['hash']
    final=read(path/'seal.json')
    if final['seal']!=dict(count=i,head=prev,manifest=digest(meta),state=digest(read(path/'state.json'))):raise ValueError('封存校验失败')
    pk.verify(bytes.fromhex(final['sig']),canonical(final['seal']))
    return i

@lru_cache(None)
def codec(enc):
    if enc=='o200k_base':return tiktoken.get_encoding(enc)
    if enc=='qwen3':return tokenizers.Tokenizer.from_file(str(HOME/'models/tokenizer.json'))
    raise ValueError('目前没有该模型的独立分词器')
def count(text,enc):
    if not enc:return None
    coder=codec(enc)
    if enc=='qwen3':return len(coder.encode(text,add_special_tokens=False).ids)
    return len(coder.encode_ordinary(text))
def plain_count(v):
    return v if type(v)==int and v>=0 else None
def call(j,task):
    role=task['role']
    c=j.channels[role]
    key=secret(c)
    local=count(task['prompt'],c['encoding'])
    cap=task['cap']
    rq={'model':c['model'],'messages':[{'role':'user','content':task['prompt']}],'stream':False}
    rq.update(task.get('params',{}))
    rq['max_completion_tokens' if 'reasoning_effort' in rq else 'max_tokens']=cap
    reserved=j.reserve(c,local if local is not None else len(task['prompt'].encode()),cap)
    row=dict(task={k:v for k,v in task.items() if k!='prompt'},request=rq,started=now(),ok=False,
        local_in=local,local_out=None,encoding=c['encoding'],reserve=reserved,response=None,
        request_id=None,http=None,answer='',finish=None,reported_in=None,reported_out=None,
        cached=None,reasoning=None,model=None,visible_delta=None,cost=None,error=None)
    start=time.perf_counter()
    try:
        with requests.Session() as s:
            s.trust_env=False
            resp=s.post(c['url']+'/chat/completions',headers={'Authorization':'Bearer '+key},
                        json=rq,timeout=(12,180),allow_redirects=False)
        row['http']=resp.status_code
        row['request_id']=(resp.headers.get('x-request-id') or resp.headers.get('request-id') or '').replace(key,'[redacted]')[:160]
        body=re.sub(r'sk-[a-zA-Z0-9_-]{12,}','[redacted]',resp.content.decode('utf-8','replace').replace(key,'[redacted]'))
        if resp.status_code!=200:
            row.update(error='HTTP '+str(resp.status_code),response=body[:1400])
        else:
            d=json.loads(body)
            row['response']=d
            choice=d['choices'][0]
            msg=choice['message']
            answer=msg.get('content') or ''
            if not isinstance(answer,str):raise ValueError('非文本响应')
            u=d.get('usage') or {}
            detail=u.get('completion_tokens_details') or u.get('output_tokens_details') or {}
            pt=plain_count(u.get('prompt_tokens',u.get('input_tokens')))
            ct=plain_count(u.get('completion_tokens',u.get('output_tokens')))
            think=plain_count(detail.get('reasoning_tokens',u.get('reasoning_tokens')))
            cache=plain_count((u.get('prompt_tokens_details') or u.get('input_tokens_details') or {}).get('cached_tokens',u.get('prompt_cache_hit_tokens')))
            out=count(answer,c['encoding'])
            hidden=msg.get('reasoning') or msg.get('reasoning_content') or '<think>' in answer or 'reasoning_effort' in rq
            plain=not (msg.get('tool_calls') or msg.get('function_call') or msg.get('audio') or msg.get('refusal') or detail.get('audio_tokens') or detail.get('rejected_prediction_tokens') or '<think>' in answer)
            delta=None
            if (plain and out is not None and ct is not None and
                (think is not None or (not hidden and c['model'] in ['gpt-4.1-nano','gpt-4.1-mini','gpt-4o-mini','qwen3-30b-a3b-instruct-2507']))):
                delta=ct-(think or 0)-out
            charge=None if pt is None or ct is None else (pt*c['input']+ct*c['output'])/1e6
            row.update(ok=True,answer=answer,model=d.get('model'),finish=choice.get('finish_reason'),local_out=out,
                       reported_in=pt,reported_out=ct,cached=cache,reasoning=think,visible_delta=delta,cost=charge)
    except requests.RequestException as ex:row['error']=type(ex).__name__
    except (ValueError,TypeError,KeyError,IndexError,AttributeError) as ex:row['error']='响应格式异常 '+type(ex).__name__
    row.update(ms=round(1000*(time.perf_counter()-start)),ended=now())
    return row
