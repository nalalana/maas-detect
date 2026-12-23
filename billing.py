"""Optional local reconciliation. Amounts must come from actual itemized provider statements."""
import csv
from collections import defaultdict
from decimal import Decimal
from pathlib import Path
from core import entries,RESULTS,verify,identity
def reconcile(file):
    if not file:raise ValueError('请指定 --csv 账单路径')
    index=defaultdict(set)
    anchor=identity()[1]
    for p in RESULTS.glob('2*'):
        if not (p/'seal.json').exists():continue
        verify(p,anchor)
        for event in entries(p):
            r=event['record']
            if not r['ok']:continue
            for key in [r.get('request_id'),r['response'].get('id')]:
                if key:index[key].add((p.name,r['seq'],r['reported_in'],r['reported_out']))
    charged=defaultdict(list)
    seen=set()
    unmatched=0
    details=[]
    with Path(file).open(encoding='utf-8-sig',newline='') as f:
        reader=csv.DictReader(f)
        if not {'request_id','line_id','amount','input_tokens','output_tokens'}<=set(reader.fieldnames or []):raise ValueError('需要请求 ID、明细 ID、金额和输入输出用量')
        for item in reader:
            line=item['line_id'].strip()
            if not line or line in seen:raise ValueError('账单行 ID 为空或重复，请先核对原始账单')
            seen.add(line)
            key=item['request_id'].strip()
            amount=Decimal(item['amount'])
            if not amount.is_finite():raise ValueError('无效金额')
            if len(index[key])!=1:
                unmatched+=1
                continue
            ref=next(iter(index[key]))
            charged[ref].append((line,amount,int(item['input_tokens']),int(item['output_tokens'])))
    for (rid,n,pt,ct),items in charged.items():
        paid=[v for v in items if v[1]>0]
        details.append(dict(batch=rid,seq=n,net=str(sum(v[1] for v in items)),lines=[v[0] for v in items],
            multiple_debits=len(paid)>1,mismatch=any((v[2],v[3])!=(pt,ct) for v in paid)))
    return dict(matched=len(charged),unmatched_or_ambiguous_lines=unmatched,items=details)

