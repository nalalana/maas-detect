"""Fetch only pinned public artifacts. No credentials are used here."""
from pathlib import Path
import hashlib, requests, zipfile, io, os, shutil

HOME = Path(__file__).resolve().parent
EXT = HOME / 'external'
CACHE = HOME / 'runtime'
O2 = 'https://openaipublic.blob.core.windows.net/encodings/o200k_base.tiktoken'
Q3 = 'https://modelscope.cn/models/Qwen/Qwen3-30B-A3B-Instruct-2507/resolve/master/tokenizer.json'
SOURCES = {
    'Ikaleio/dubias': ('0acc4f08693ec4d8b522166727c771858f184a26', ['sdk/python/src/lmfpd/', 'data/shared_detector.bin','data/unified_bank.json','data/unified_reference.jsonl','data/enrollment-suite.json','data/README.md','sdk/python/README.md']),
    'NVIDIA/RULER': ('db43f92ff634bbce1c33d1fb15858aec4bba509a', ['scripts/data/synthetic/constants.py','scripts/data/synthetic/niah.py','scripts/eval/synthetic/constants.py']),
    'openai/grade-school-math': ('3101c7d5072418e28b9008a6636bde82a006892c', ['grade_school_math/data/test.jsonl']),
    'openai/human-eval': ('b9453e8f1865df0a0057a1383767caa400acfbcf', ['data/HumanEval.jsonl.gz'])
}
def fetch(file, url, checksum=None):
    path=CACHE/file
    if not path.exists():
        with requests.Session() as s:
            s.trust_env=False
            r=s.get(url,timeout=75)
            r.raise_for_status()
            path.write_bytes(r.content)
    data=path.read_bytes()
    if checksum and hashlib.sha256(data).hexdigest()!=checksum:
        raise RuntimeError('校验失败 '+file)
    return data

def setup():
    for d in (CACHE,EXT,HOME/'private',HOME/'results',HOME/'models'):
        d.mkdir(exist_ok=True)
    for repo,(sha,paths) in SOURCES.items():
        name=repo.split('/')[-1]
        with zipfile.ZipFile(io.BytesIO(fetch(name+'.zip','https://codeload.github.com/'+repo+'/zip/'+sha))) as z:
            if z.comment.decode()!=sha:
                raise ValueError('提交不一致 '+repo)
            for item in z.namelist():
                rel=item.partition('/')[2]
                if item.endswith('/') or not (rel in ['README.md','LICENSE'] or any(rel==p or (p.endswith('/') and rel.startswith(p)) for p in paths)):continue
                out=EXT/name/rel
                if not out.resolve().is_relative_to(EXT.resolve()):raise ValueError(rel)
                out.parent.mkdir(exist_ok=True,parents=True)
                out.write_bytes(z.read(item))
        print(name,sha[:10])
    tdir=HOME/'models'
    (tdir/hashlib.sha1(O2.encode()).hexdigest()).write_bytes(fetch('o200k',O2,'446a9538cb6c348e3516120d7c08b09f57c36495e2acfffe59a5bf8b0cfb1a2d'))
    (tdir/'tokenizer.json').write_bytes(fetch('qtok',Q3,'aeb13307a71acd8fe81861d94ad54ab689df773318809eed3cbe794b4492dae4'))
    print('o200k_base & Qwen3')
if __name__=='__main__':setup()
