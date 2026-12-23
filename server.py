"""Loopback-only viewer and explicit one-shot controls for the local lab."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs
from pathlib import Path
import re, threading, json, secrets, csv, io, time, os, sys, traceback
from collections import Counter,defaultdict
from functools import lru_cache
from core import HOME,RESULTS,PRIVATE,API,identity,read,entries,verify,canonical
from lab import folder,bundle,launch,PLANS,channels,batch,reserve,PRESETS,limits
from analysis import summarize
from historical import reference_regression
from evaluation import evaluate_path
from trial import launch_trial,calibration
import vault, recheck, livecheck
WEB=HOME/'web'
nonce=secrets.token_urlsafe(24)
runlock=threading.Lock()
cachelock=threading.RLock()
job={'active':False}
TRIAL_LIMITS={'calibrate':.06,'short':.04,'blind':.44,'monitor':.02,'monitor100':.08,'challenge':.009}
@lru_cache(1)
def history_files(stamp):
    return vault.verified()
@lru_cache(1)
def recovered(stamp):
    return recheck.survey(history_files(stamp))
def reuse(force=False):
    with cachelock:
        if force:
            recovered.cache_clear()
            history_files.cache_clear()
        return recovered(vault.stamp())
def options_live(args):
    return (args.get('plan'),args.get('n'),args.get('rate',.01),args.get('preset','tier'),False)
@lru_cache(1)
def checks(stamp):
    return reference_regression()
def changed(path):
    return tuple((f.stat().st_mtime_ns,f.stat().st_size) if f.exists() else None
                 for f in [path/name for name in ('state.json','meta.json','seal.json','events.jsonl')])
@lru_cache(32)
def cached(path,stamp):
    sealed=(path/'seal.json').exists()
    if sealed:verify(path,identity()[1])
    d=summarize(path)
    d['verified']=sealed
    plan=d['meta']['plan']
    if sealed and d['state']['status']=='finished':
        try:
            if plan=='calibrate':d['selection']=calibration(path.name)
            if plan in ('blind','monitor'):d['evaluation']=evaluate_path(path)
        except Exception as e:
            d['review_error']='本批次或基准校验未通过，暂停展示结论。'+type(e).__name__
    return d
def load(path):
    with cachelock:
        stamp=changed(path)
        meta=read(path/'meta.json')
        if meta.get('reference'):
            stamp+=changed(folder(meta['reference']))
        if meta.get('secondary'):
            stamp+=changed(folder(meta['secondary']['control']))
        return cached(path,stamp)
def all_runs():
    out=[]
    bad=[]
    for p in sorted(RESULTS.glob('2*'),reverse=True):
        if not (p/'state.json').exists():continue
        try:out.append(load(folder(p.name)))
        except Exception as e:
            print('invalid',p.name,type(e).__name__,flush=True)
            bad.append(p.name)
    old=tuple((p.name,changed(p)) for p in vault.sealed())
    try:history=checks(old) if not bad else []
    except Exception:history=[]
    return dict(runs=out,bad=bad,csrf=nonce,job=job.copy(),history=history,trial_limits=TRIAL_LIMITS,limits=PLANS,profiles=PRESETS,prices={k:limits(k) for k in PRESETS},configured=(PRIVATE/'agicto.key').is_file(),
                custom=(PRIVATE/'targets.json').exists(),endpoint=API)
def event(path,seq):
    load(path)
    e=next(e for e in entries(path) if e['record']['seq']==seq)
    r=e['record']
    resp=r['response']
    # Replies with private reasoning are preserved on disk. Only the visible answer is rendered.
    if isinstance(resp,dict):
        r['response']={k:resp.get(k) for k in ['id','model','created','usage','system_fingerprint']}
        if r['ok'] and r['task']['kind'] in ('choice','route'):
            r['response']['logprobs']=resp['choices'][0].get('logprobs')
    return e
def calls_csv(path):
    d=load(path)
    rows=d['rows']
    output=io.StringIO(newline='')
    writer=csv.writer(output)
    fields=['seq','started','role','kind','case','requested','model','request_id','response_id','http','ms','finish','local_in','reported_in','cached','local_out','reported_out','reasoning','visible_delta','cost','flags','score']
    writer.writerow(fields)
    def cell(v):
        if isinstance(v,(dict,list)):v=json.dumps(v,ensure_ascii=False)
        if isinstance(v,str) and re.match(r'^\s*[=+@\-\r\t]',v):return "'"+v
        return v
    for row in rows:writer.writerow([cell(row[k]) for k in fields])
    return output.getvalue().encode('utf-8-sig')
def start(args):
    global job
    name=args.get('plan')
    if name not in PLANS and name not in TRIAL_LIMITS and name not in livecheck.MODES:raise ValueError('请选择检测组')
    if name in livecheck.MODES:
        preview=livecheck.public_plan(*options_live(args))[0]
        if args.get('budget')!=preview['upper'] or args.get('anchors')!=preview['anchors']:
            raise ValueError('请重新核对本轮参考和费用上限')
    parent=args.get('parent','')
    if name=='retest':folder(parent)
    else:parent=''
    seq=args.get('seq')
    if seq is not None and (type(seq)!=int or seq<1):raise ValueError('序号无效')
    custom=False
    preset=args.get('preset','default')
    if preset not in PRESETS:raise ValueError('模型组合无效')
    ref=args.get('ref','')
    control=args.get('control','') if name in ('challenge','monitor','monitor100') else ''
    if name in TRIAL_LIMITS and name!='calibrate':
        source=load(folder(ref))
        if not source.get('selection') or source['meta'].get('custom'):raise ValueError('请选择已验签的 AGICTO 概率参考批次')
    if name=='challenge' and not control:raise ValueError('需要完整盲测作为对照')
    if control:
        base=load(folder(control))
        if base['meta'].get('reference')!=ref or base.get('evaluation',{}).get('secondary',{}).get('kind')!='retrospective':
            raise ValueError('完整盲测与参考不匹配')
    if name=='retest':
        source=load(folder(parent))
        if source['meta'].get('custom') or any(c['url']!=API for c in source['meta']['channels'].values()):
            raise ValueError('自定义上游请通过命令行复测')
    opts=dict(parent=parent,seq=seq,custom=custom,preset=preset,expand=args.get('expand') is not False)
    if not runlock.acquire(False):raise ValueError('已有批次在运行')
    job=dict(active=True,plan=name)
    def background():
        global job
        try:
            if name in livecheck.MODES:rid=livecheck.collect(*options_live(args),args['budget'],args['anchors'])
            elif name in TRIAL_LIMITS:rid=launch_trial(name,ref,preset,control=control)
            else:rid=launch(name,**opts)
            job=dict(active=False,id=rid)
        except (RuntimeError,ValueError) as e:job=dict(active=False,error=str(e)[:200])
        except Exception as e:job=dict(active=False,error='任务未完成，请检查连接或配置。'+type(e).__name__)
        finally:runlock.release()
    threading.Thread(target=background,daemon=False).start()
class Handler(BaseHTTPRequestHandler):
    def log_message(self,fmt,*args):pass
    def send(self,status,data,mime='application/json; charset=utf-8',name=None):
        body=data if isinstance(data,bytes) else canonical(data)
        self.send_response(status)
        for k,v in [('Content-Type',mime),('Content-Length',str(len(body))),('Cache-Control','no-store'),
                    ('Content-Security-Policy',"default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; style-src 'self' 'unsafe-inline'; form-action 'none'"),
                    ('Cross-Origin-Resource-Policy','same-origin'),('X-Content-Type-Options','nosniff'),('Referrer-Policy','no-referrer')]:
            self.send_header(k,v)
        if name:self.send_header('Content-Disposition','attachment; filename="'+name+'"')
        self.end_headers()
        self.wfile.write(body)
    def allowed(self):
        return self.headers.get('Host')=='127.0.0.1:%d'%self.server.server_port and (self.path=='/' or self.headers.get('Sec-Fetch-Site') not in ['cross-site','same-site'])
    def do_GET(self):
        try:
            if not self.allowed():return self.send(403,{})
            uri=urlsplit(self.path)
            static={'/':('index.html','text/html; charset=utf-8'),'/style.css':('style.css','text/css'),'/research.js':('research.js','text/javascript; charset=utf-8'),'/app.js':('app.js','text/javascript; charset=utf-8')}
            static['/reuse.js']=('reuse.js','text/javascript; charset=utf-8')
            if uri.path in static:
                file,mime=static[uri.path]
                return self.send(200,(WEB/file).read_bytes(),mime)
            if uri.path=='/api/snapshot':return self.send(200,all_runs())
            if uri.path=='/api/reuse':
                try:return self.send(200,reuse())
                except Exception as ex:return self.send(409,{'error':'复算已停止，请核验批次完整性。'+type(ex).__name__})
            if uri.path=='/api/health':return self.send(200,{'service':'maas-lab','active':job['active']})
            if uri.path=='/favicon.ico':return self.send(204,b'')
            q=parse_qs(uri.query)
            p=folder(q['id'][0])
            if uri.path=='/api/matches':
                return self.send(200,vault.match(history_files(vault.stamp()),p.name,int(q['seq'][0])))
            if uri.path=='/api/event':return self.send(200,event(p,int(q['seq'][0])))
            if uri.path=='/api/verify':return self.send(200,{'verified':verify(p,identity()[1]),'head':read(p/'seal.json')['seal']['head']})
            if uri.path=='/api/csv':return self.send(200,calls_csv(p),'text/csv; charset=utf-8',p.name+'.csv')
            if uri.path=='/api/bundle':return self.send(200,bundle(p),'application/zip',p.name+'.zip')
            self.send(404,{})
        except (BrokenPipeError,ConnectionResetError,ConnectionAbortedError):return
        except (ValueError,KeyError,FileNotFoundError,StopIteration):self.send(404,{'error':'找不到批次、记录或封存文件'})
        except Exception:self.send(409,{'error':'本机校验失败'})
    def do_POST(self):
        try:
            if (not self.allowed() or self.headers.get('Origin')!='http://127.0.0.1:%d'%self.server.server_port
                or self.headers.get('Content-Type')!='application/json' or not secrets.compare_digest(self.headers.get('X-Lab',''),nonce)):
                return self.send(403,{})
            size=int(self.headers.get('Content-Length','0'))
            if size<=0 or size>2048:return self.send(400,{})
            data=json.loads(self.rfile.read(size))
            if self.path=='/api/recompute':return self.send(200,reuse(True))
            if self.path=='/api/backup':
                with cachelock:
                    receipt=vault.backup(vault.verified())
                    recovered.cache_clear()
                    return self.send(200,receipt)
            if self.path=='/api/planlive':return self.send(200,livecheck.public_plan(*options_live(data))[0])
            if self.path=='/api/start' and data.get('confirmed') is True:start(data)
            elif self.path=='/api/stop':
                p=folder(data['id'])
                if (p/'seal.json').exists():raise ValueError('批次已结束')
                (p/'stop').touch()
            else:return self.send(404,{})
            self.send(202,{'ok':True})
        except Exception as e:self.send(400,{'error':str(e) if isinstance(e,ValueError) else '请求无效'})
def serve(port):
    s=ThreadingHTTPServer(('127.0.0.1',port),Handler)
    print(f'http://127.0.0.1:{port}',flush=True)
    s.serve_forever()
