"""Local-only, read-only evidence catalogue and deduplicated backups of signed runs."""
from __future__ import annotations
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
import argparse, json, os, re, secrets, tempfile, zipfile
from core import HOME, RESULTS, PRIVATE,digest,entries,identity,read,verify

BACKUPS=HOME/'backups'
FILES=('meta.json','events.jsonl','state.json','seal.json')
ID=re.compile(r'\d{8}-\d{6}-[0-9a-f]{6}')

@dataclass
class Run:
    path:Path
    meta:dict
    rows:list
    head:str
    @property
    def id(self):return self.path.name

def sealed():
    return [p for p in sorted(RESULTS.iterdir()) if ID.fullmatch(p.name)
            and p.is_dir() and p.resolve().parent==RESULTS.resolve() and (p/'seal.json').is_file()]

def stamp():
    return tuple((p.name,tuple((q.stat().st_size,q.stat().st_mtime_ns) if q.is_file() else None
                 for q in (p/k for k in FILES))) for p in sealed())

def verified(paths=None,public_key=None):
    pk=public_key or identity()[1]
    records={}
    for p in (sealed() if paths is None else paths):
        count=verify(p,pk)
        m=read(p/'meta.json')
        if m['id']!=p.name:raise ValueError('签名批次与目录不一致')
        rows=[x['record'] for x in entries(p)]
        if len(rows)!=count:raise ValueError('读取中批次变化')
        records[p.name]=Run(p,m,rows,read(p/'seal.json')['seal']['head'])
    return records

@contextmanager
def archived(file,public_key=None):
    """Read an evidence pack in isolation. No dependency on the live results folder."""
    if not public_key:
        if not (PRIVATE/'signing.key').is_file():raise ValueError('请提供原设备保存的核验公钥')
        public_key=identity()[1]
    if not re.fullmatch('[0-9a-f]{64}',public_key):raise ValueError('公钥格式不正确')
    with tempfile.TemporaryDirectory() as tmp,zipfile.ZipFile(file) as z:
        paths={}
        if len(set(z.namelist()))!=len(z.namelist()) or not z.namelist():
            raise ValueError('归档为空或存在重复条目')
        if sum(i.file_size for i in z.infolist())>2**31:raise ValueError('归档解压空间超过本机读取限制')
        for item in z.infolist():
            rid,sep,key=item.filename.partition('/')
            if not sep or not ID.fullmatch(rid) or key not in FILES:raise ValueError('归档中存在非批次条目')
            root=paths.setdefault(rid,Path(tmp)/rid)
            root.mkdir(exist_ok=True)
            with z.open(item) as src,(root/key).open('xb') as dest:
                while chunk:=src.read(1<<20):dest.write(chunk)
        runs=verified([paths[i] for i in sorted(paths)],public_key)
        if re.fullmatch(r'maas-[0-9a-f]{16}\.zip',Path(file).name) and Path(file).name!=backup_path(runs).name:
            raise ValueError('备份批次清单与名称不一致')
        yield runs

def key_for(run,r):
    # Distinct channels, generation settings, templates and models must never be conflated.
    cfg=run.meta['channels'][r['task']['role']]
    return digest([cfg['url'],r['request']])

def describe(runs):
    total=Counter(dict.fromkeys(('calls','requests','responses','usage','failed','length','empty',
                                 'probabilities','duplicate_id','missing_id'),0))
    seen=set()
    available=set()
    per=[]
    ids=set()
    for run in runs.values():
        counts=Counter()
        for r in run.rows:
            counts['calls']+=1
            if not r['request'].get('messages'):raise ValueError('缺少原始请求')
            counts['requests']+=1
            k=key_for(run,r)
            seen.add(k)
            if not r['ok']:
                counts['failed']+=1
                if not r.get('error'):raise ValueError('缺少失败原因')
                continue
            response=r['response']
            choice=response['choices'][0]
            if (choice['message'].get('content') or '')!=r['answer']:raise ValueError('回答与响应不一致')
            counts['responses']+=1
            counts['usage']+=int(bool(response.get('usage')))
            counts['empty']+=int(not bool(r['answer'].strip()))
            counts['length']+=int(r['finish']=='length')
            counts['probabilities']+=int(bool(choice.get('logprobs')))
            token=response.get('id')
            if token:
                counts['duplicate_id']+=int(token in ids)
                ids.add(token)
            else:counts['missing_id']+=1
            available.add(k)
        total.update(counts)
        per.append(dict(id=run.id,plan=run.meta['plan'],planned=run.meta['planned'],
                        **{f:counts[f] for f in ('calls','responses','usage','empty','failed','length','probabilities')}))
    return dict(totals=dict(total),runs=per[::-1],unique_requests=len(seen),available=len(available),
                unique_responses=len(ids),signed=len(per),manifest=manifest(runs))

def match(runs,rid,seq):
    run=runs[rid]
    if seq<1 or seq>len(run.rows):raise ValueError('序号超出范围')
    target=key_for(run,run.rows[seq-1])
    return [dict(id=a.id,seq=x['seq'],ok=x['ok'],started=x['started'],finish=x['finish'])
            for a in runs.values() for x in a.rows if key_for(a,x)==target]

def manifest(runs):
    return digest([(r.id,r.head,digest(read(r.path/'seal.json'))) for r in runs.values()])

def backup_path(runs):
    return BACKUPS/('maas-'+manifest(runs)[:16]+'.zip')

def verify_backup(file,runs):
    # Recover only known file names into a fresh local temp dir. No extractall or source writes.
    pk=identity()[1]
    with tempfile.TemporaryDirectory(dir=BACKUPS) as tmp,zipfile.ZipFile(file) as z:
        expected={r.id+'/'+k for r in runs.values() for k in FILES if (r.path/k).is_file()}
        if len(z.namelist())!=len(expected) or set(z.namelist())!=expected:raise ValueError('备份文件与批次不匹配')
        n=0
        for r in runs.values():
            p=Path(tmp)/r.id
            p.mkdir()
            for k in FILES:
                if not (r.path/k).is_file():continue
                info=z.getinfo(r.id+'/'+k)
                if info.file_size!=(r.path/k).stat().st_size:raise ValueError('长度不一致')
                b=z.read(info)
                if b!=(r.path/k).read_bytes():raise ValueError('备份与原始批次不一致')
                (p/k).write_bytes(b)
            n+=verify(p,pk)
        return n

def backup(runs):
    if not runs:raise ValueError('当前没有已封存批次')
    BACKUPS.mkdir(exist_ok=True)
    f=backup_path(runs)
    if not f.exists():
        temp=f.with_suffix('.'+secrets.token_hex(5)+'.tmp')
        try:
            with zipfile.ZipFile(temp,'x',compression=zipfile.ZIP_DEFLATED,compresslevel=6) as z:
                for r in runs.values():
                    for k in FILES:
                        if (r.path/k).is_file():z.write(r.path/k,r.id+'/'+k)
            verify_backup(temp,runs)
            if not f.exists():os.rename(temp,f)
        finally:temp.unlink(missing_ok=True)
    return dict(path=str(f),bytes=f.stat().st_size,verified=verify_backup(f,runs))

if __name__=='__main__':
    a=argparse.ArgumentParser(description='本地问答核对、精确匹配与备份。无模型调用')
    a.add_argument('action',choices=('audit','match','backup'),nargs='?',default='audit')
    a.add_argument('--id')
    a.add_argument('--seq',type=int,default=1)
    args=a.parse_args()
    d=verified()
    if args.action=='match' and args.id not in d:a.error('请用 --id 指定已封存批次')
    print(json.dumps(backup(d) if args.action=='backup' else match(d,args.id,args.seq)
                     if args.action=='match' else describe(d),ensure_ascii=False,indent=2))
