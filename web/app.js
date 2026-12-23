'use strict';
const $=s=>document.querySelector(s), app=$('#app');
const esc=x=>String(x??'—').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmt=x=>x==null?'—':Number(x).toLocaleString('en-US'), pct=x=>x==null?'—':(x*100).toFixed(1)+'%', dec=(x,n=3)=>x==null?'—':Number(x).toFixed(n);
const tm=x=>x?.slice(11,19),when=x=>x?.slice(5,10)+' '+tm(x);
const sum=(r,k)=>r.reduce((a,x)=>a+(Number(x[k])||0),0), set=a=>[...new Set(a)], nonempty=v=>v!=null;
const tabs={home:'运行总览',reuse:'离线复算',trial:'概率盲测',identity:'行为指纹',skills:'能力对照',tokens:'Token 计量',calls:'请求明细'};
const types={route:'概率指纹',echo:'回显计量',meter:'定长计量',choice:'行为选择',bank:'数字指纹',math:'数学推理',instruction:'指令遵循',precision:'小数精度',context:'长上下文',output:'长输出',code:'代码单测',reason:'推理档位',connection:'端点验证'};
const titles={plain:'纯文本检测',lottery:'独立随机路由',watch:'概率抽检',blind:'真实路由盲测',calibrate:'参考选题',monitor:'单路检测',signal:'概率探测',echo:'输出计量',connect:'端点验证',bank:'Dubias 指纹',matched:'公开同题对照',fingerprint:'三组行为采样',capacity:'综合能力与计量',context:'上下文梯度',meter:'Token 计量',reason:'高低档推理',quick:'快速核验',all:'全套核验',retest:'异常复测'};
const roles={C:'留出 C',T:'待测 T',A:'基线 A',B:'对照 B',R:'推理 R',D:'指纹 D',Q:'候选 Q'};
let data={runs:[]}, runs=[], rows=[],id='',mode='home',messageTimer,filters={},page=0,signature='',updating=false;
const pill=(v,c='')=>`<span class="pill ${c}">${esc(v)}</span>`;
const box=(title,body,end='',foot='')=>`<div class="card"><div class="panelTitle"><h2>${title}</h2>${end}</div>${body}${foot?' <p class="note foot">'+foot+'</p>':''}</div>`;
const stat=(l,value,hint)=>`<div class="stat"><span>${l}</span><strong class="num">${value}</strong><small>${hint}</small></div>`;
const stats=(...s)=>`<div class="stats">${s.join('')}</div>`;
const table=(heads,lines)=>`<div class="scroll"><table><thead><tr>${heads.map(h=>'<th>'+h+'</th>').join('')}</tr></thead><tbody>${lines.map(line=>'<tr>'+line.map(x=>'<td>'+(x??'—')+'</td>').join('')+'</tr>').join('')}</tbody></table></div>`;
const empty=(s='该组暂无可用的观测')=>`<div class="empty">${s}</div>`;
const bar=(v,alt=false)=>`<span class="track ${alt?'alt':''}"><b style="width:${100*v}%"></b></span>${pct(v)}`;
const title=(t,sub,actions='')=>`<div class="title"><div><h1>${t}</h1><p>${sub}</p></div><div class="actions">${actions}</div></div>`;
const view=(rid,seq,txt)=>`<button class="link" data-event="${rid}:${seq}">${esc(txt??'#'+seq)}</button>`;
const link=(rid,m='calls',text='明细')=>`<a href="#${m}/${rid}">${esc(text)}</a>`;
const opt=(k,t,chosen)=>`<option value="${esc(k)}" ${chosen===k?'selected':''}>${esc(t)}</option>`;
const select=(list,cur)=>`<select id="pick" aria-label="切换批次">${list.map(x=>opt(x.meta.id,when(x.meta.started)+' · '+name(x),cur)).join('')}</select>`;
const name=r=>r.meta.plan==='blind'&&r.meta.secondary?'双信号复核':titles[r.meta.plan]||r.meta.plan;
const group=(k,sel)=>rows.filter(x=>x.kind===k&&(!sel||sel===x.rid));
const models=r=>set(r.rows.map(x=>x.requested)).join('  /  ');
const endpoint=r=>set(r.rows.map(x=>r.meta.channels[x.role].url)).join('  /  ');
const logrow=r=>r.flags.length?pill(r.flags[0],r.ok?'warn':'bad'):pill('已返回','good');
const runTools=r=>r.verified?`<a class="btn" href="/api/csv?id=${r.meta.id}">导出 CSV</a><a class="btn" href="/api/bundle?id=${r.meta.id}">证据包</a><button data-verify="${r.meta.id}">验签</button>`:`<button data-stop="${r.meta.id}">停止后续调用</button>`;
async function api(path,body){
 const r=await fetch(path,body?{method:'POST',headers:{'Content-Type':'application/json','X-Lab':data.csrf},body:JSON.stringify(body)}:{cache:'no-store'});
 const d=await r.json();
 if(!r.ok)throw Error(d.error||'本地接口不可用');
 return d
}
function toast(msg){
 clearTimeout(messageTimer);let e=$('#toast');e.textContent=msg;e.style.display='block';
 messageTimer=setTimeout(()=>e.style.display='none',4400)
}
function trend(){
 let history=runs.filter(r=>r.fingerprint && r.verified).reverse();
 if(!history.length)return empty('完成三组行为采样后显示分布差异');
 let max=Math.max(.1,...history.flatMap(x=>[x.fingerprint.ta,x.fingerprint.tb]));
 max=Math.min(1,Math.ceil(max*10+0.5)/10);
 let y=n=>178-151*n/max;
 let w=Math.min(38,210/history.length);
 let graph=Array.from({length:5},(_,i)=>`<path d="M50 ${y(max*i/4)} H628" stroke="#e8edf5" stroke-dasharray="4 4"/><text x="11" y="${y(max*i/4)+4}">${dec(max*i/4,2)}</text>`).join('');
 history.forEach((r,i)=>{
    let x=50+575*(i+.5)/history.length,a=r.fingerprint;
    [a.ta,a.tb].forEach((v,j)=>{
      let left=x+(j?3:-w-3);
      graph+=`<rect x="${left}" y="${y(v)}" width="${w}" height="${178-y(v)}" fill="${j?'#0d9a90':'#3367db'}" rx="4"><title>${dec(v,4)}</title></rect>`;
      if(history.length<6)graph+=`<text x="${left+w/2}" text-anchor="middle" y="${y(v)-7}" fill="#223953">${dec(v)}</text>`;
    });
    if(i%Math.ceil(history.length/6)===0)graph+=`<text x="${x}" y="201" text-anchor="middle">${tm(r.meta.started)}</text>`;
 });
 const combinations=set(history.map(r=>r.meta.channels.T.model+' / '+r.meta.channels.B.model));
 return `<div class="pad"><svg class="chart" viewBox="0 0 640 208" font-size="12" fill="#708197" role="img" aria-label="分批次平均 JS 散度">${graph}</svg>${combinations.length>1?'<small class="block">目标 / 对照按批次区分，不同组合不能直接比较。</small>':''}<div class="row">${history.slice(-5).map(r=>link(r.meta.id,'identity',tm(r.meta.started).slice(0,5)+' · '+r.meta.channels.T.model.replace('gpt-','')+' / '+r.meta.channels.B.model.replace('gpt-',''))).join('　')}</div></div>`
}
function home(){
 const ok=rows.filter(x=>x.ok),invalid=rows.length-ok.length,priced=rows.filter(x=>x.cost!=null),sealed=runs.filter(r=>r.verified).length;
 const ts=rows.map(x=>x.started).sort(),vol=sum(ok,'reported_in')+sum(ok,'reported_out');
 const links=(items)=>items.map(([a,b,count,to])=>`<div class="lineItem"><div class="flex"><strong>${a}</strong><small>${b}</small></div><a href="${to}">${count} ›</a></div>`).join('');
 const mismatch=rows.filter(x=>x.reasoning!=null&&x.reported_out!=null&&x.reasoning>x.reported_out).length;
 const delta=rows.filter(x=>x.flags.includes('可见输出差额')).length;
 const mainMeter=runs.find(x=>x.fits.T);
 const range=ts.length?when(ts[0])+'  至  '+when(ts.at(-1)):'暂无采集';
 let body=title('运行总览',esc(range)+'　·　'+esc(set(runs.flatMap(r=>r.rows.map(x=>r.meta.channels[x.role].url))).join(' / ')||data.endpoint),' <button id="refresh">刷新数据</button>');
 body+=stats(stat('实际调用',fmt(rows.length),fmt(runs.length)+' 个批次 · '+set(rows.map(x=>x.requested)).length+' 个请求型号'),
 stat('成功返回',fmt(ok.length),invalid+' 次失败或超时'),
 stat('上报 Token',fmt(vol),'输入 '+fmt(sum(ok,'reported_in'))+'  /  输出 '+fmt(sum(ok,'reported_out'))),
 stat('估算费用','¥ '+dec(sum(priced,'cost'),4),'已覆盖 '+priced.length+' 次 · 按未折扣单价'));
 body+=`<div class="split">${box('行为指纹 · 分时对照',trend(),'<div class="legend"><span><i></i>T 与 A</span><span><i class="other"></i>T 与 B</span></div>', '同题答案分布的平均 JS 散度，越低越接近。横轴为本地批次开始时间。 '+link('','identity','查看分布 →'))}
 ${box('核验线索','<div class="pad">'+links([
 ['推理量超过总输出','检查原始 usage 字段',mismatch+' 条','#calls//reason'],
 ['可见输出差额','扣除上报推理量后仍相差超过 2 个 Token',delta+' 条','#calls//delta'],
 ['请求未完成','包含上游错误和连接超时',invalid+' 条','#calls//failed'],
 ['输入计量'+(mainMeter?' · 斜率 '+dec(mainMeter.fits.T.a,4):''),mainMeter?'最近定长样本的固定开销为 '+dec(mainMeter.fits.T.b,1)+' 个 Token':'暂无可比数据','查看','#tokens']
 ])+'</div>','', '差额需结合计费规则和真实账单复核。')}</div>`;
 body+=box('检测批次',table(['开始时间','检测内容','请求型号','成功 / 调用','估算费用','本地校验','操作'],
 runs.map(r=>{
    let n=r.rows.length,good=r.rows.filter(x=>x.ok).length;
    let to=['lottery','watch','plain'].includes(r.meta.plan)?'reuse':['blind','monitor','calibrate'].includes(r.meta.plan)?'trial':r.meta.plan==='echo'?'tokens':r.fingerprint||r.bank?'identity':r.fits.T&&r.meta.plan==='meter'?'tokens':r.capabilities.length?'skills':'calls';
    return [when(r.meta.started),`<b>${link(r.meta.id,to,name(r))}</b>`,`<span class="clip" title="${esc(models(r))}">${esc(models(r))}</span>`,`${good} / ${n}`+(!r.verified?' · 共 '+r.meta.planned:''),
      '¥ '+dec(sum(r.rows,'cost'),5),r.verified?(r.state.status==='finished'?pill('签名通过','good'):pill('提前结束','warn')):pill('采集中'),
      link(r.meta.id)+'　'+(to!=='calls'?link(r.meta.id,to,'对照'):r.verified?`<button class="link" data-verify="${r.meta.id}">验签</button>`:'')]
 })),pill(sealed+' 个批次已验签','gray'),'按响应中上报的输入和输出用量估算，未扣缓存优惠。未取得逐笔账单。');
 return body
}
function identity(){
 const fps=runs.filter(x=>x.fingerprint),bs=runs.filter(x=>x.bank);
 const r=fps.find(x=>x.meta.id===id)||fps[0],b=bs.find(x=>x.meta.id===id)||bs.find(x=>x.bank.matched.length&&x.bank.used===3)||bs[0];
 let out=title('行为指纹','相同提示、相同采样参数，按题比较回答分布。',r?select(fps,r.meta.id):'');
 if(r){
   let f=r.fingerprint,c=r.meta.channels,k=r.meta.id;
   out+=stats(stat('目标有效回答',fmt(f.n),f.detail.length+' 题 · 三组排除 '+f.excluded+' 条'),stat('T 与 A 的 JS 散度',dec(f.ta,4),esc(c.A.model)),stat('T 与 B 的 JS 散度',dec(f.tb,4),esc(c.B.model)),stat('基线间 JS 散度',dec(f.ab,4),'A 与 B · 校正 p 值 '+dec(f.pab,4)));
   out+=`<div class="alert warn">${esc(f.text)}　目标 ${esc(c.T.model)}　·　${esc(endpoint(r))}</div>`;
   let counts=v=>`<code>${v.map(x=>String(x).padStart(2,' ')).join(' / ')}</code>`;
   out+=box('逐题观察频次',table(['题号','目标 T','基线 A','对照 B','JS (T,A)','JS (T,B)','检验 p (T,A)'],f.detail.map(d=>[view(k,d.seq,d.case),counts(d.counts.T),counts(d.counts.A),counts(d.counts.B),dec(d.ta,4),dec(d.tb,4),dec(d.p_ta,3)])),link(k,'calls','逐次调用 →'),'每列依次为选项 A / B / C / D 的实际次数。逐题 Fisher 精确检验，T 与 A 的最小 Holm 校正 p 值为 '+dec(f.pta,4)+'。');
   const g=f.coverage;
   out+=box('双来源参考检查',`<div class="pad">双参考均未出现的回答　<b>${g.unseen}</b> 条　　反复超出覆盖的题目　${esc(g.unsupported.join('、')||'无')}　　样本达标　${g.sufficient} 题</div>`,pill(coverageName[g.status],g.status==='compatible'?'gray':'warn'),'检查参考频数能否支持同一混合比例。两题以上各有至少一半且至少三条未覆盖回答会暂停估计。经验性拦截可能漏检。 '+link('','trial','查看第三型号回查 →'));
   if(f.alpha!=null)out+=box('双来源拟合',`<div class="pad">P(T) ≈ (1 − α) P(A) + α P(B)　　条件拟合系数 α　<b>${dec(f.alpha,4)}</b>　　95% 轮廓似然区间　${f.interval?.map(x=>dec(x,4)).join(' – ')||'不可识别'}</div>`,'','每题参考频次加 0.5 后进行约束极大似然估计。区间将参考分布视作已知，未覆盖参考误差和路由相关性。系数仅描述本批次的分布拟合。')
 }
 if(b){
   const z=b.bank;
   out+=`<div class="title"><div><h2>Dubias 公开指纹库</h2><p>${esc(models(b))} · ${z.used} 份有效回答 · ${z.limited||0} 份达到输出上限</p></div><div class="row"><select id="bankpick" aria-label="切换指纹库批次">${bs.map(x=>opt(x.meta.id,when(x.meta.started)+' · '+name(x),b.meta.id)).join('')}</select>${link(b.meta.id,'calls','原始记录')}</div></div>`;
   out+=box('参考库内排序',z.top.length?table(['名次','参考型号','家族','排序分数','库内概率'],z.top.map((x,i)=>[i+1,esc(x.model),esc(x.family_name),dec(x.score,4),x.probability==null?'样本不足':bar(x.probability)])):empty('没有足量数字可评分'),pill(z.decision,'gray'),'仅限公开库内候选。取每条回答的指定数量前缀，触及输出上限的样本单独标记。排名会随题组和采样变化，无法单凭排名确认模型身份。');
   if(z.matched.length)out+=box('与历史公开样本同题比对',table(['题号','参考渠道','参考模型','16 组频数 JS','公开回答'],z.matched.map((x,i)=>[view(b.meta.id,x.seq,x.case),esc(x.channel),esc(x.model),dec(x.js,4),`<button class="link" data-ref="${b.meta.id}:${i}">查看样本</button>`])),'','从 GitHub 读取相同无系统提示题目的真实历史回答，数值按 1 至 355 等宽分组。参考来自第三方渠道，采样时间与网关配置可能不同。')
 }
 return out+(r||b?'':empty())
}
function skills(){
 let list=runs.filter(x=>x.capabilities.length);
 let r=list.find(x=>x.meta.id===id)||list.find(x=>['capacity','all'].includes(x.meta.plan))||list[0];
 if(!r)return empty();
 const k=r.meta.id;
 let out=title('能力对照','整轮通过率计入触达上限的回答。配对检验只比较两侧都完成的同题请求。',select(list,k)+link(k,'calls','全部明细 →'));
 out+=box('各项任务完成情况',table(['任务','请求型号','完整 / 已评分','通过 / 完整','整轮通过率','95% Wilson 区间','触达上限','延迟中位数'],r.capabilities.map(c=>[
 types[c.kind]+(c.effort?' · '+(c.effort==='high'?'高':'低')+'档':''),esc(r.meta.channels[c.role].model),c.complete+' / '+c.n,c.correct+' / '+c.complete+(c.unit_total?`<small class="block">单测 ${c.units} / ${c.unit_total}</small>`:''),
 bar(c.correct/c.n,c.role==='B'||c.effort==='low'),pct(c.lower)+' – '+pct(c.upper),c.len_stop,dec(c.ms/1000,2)+' s'
 ])),link(k,'calls',when(r.meta.started)),'重复题之间存在相关性，区间仅供参考。精度题用十进制比较检验数值敏感性，无法据此确定量化位宽。');
 if(r.comparisons.length)out+=box('配对差异',table(['任务','对照顺序','左侧胜','右侧胜','持平','排除调用','双侧 p 值','平均 JS 散度'],r.comparisons.map(c=>[types[c.kind],c.pair.map(v=>v==='high'?'高档':v==='low'?'低档':roles[v]).join(' / '),c.wins,c.loss,c.ties,c.dropped,dec(c.p,4),dec(c.js,4)])),'','每道题先对重复调用取均值，再对非平局题使用配对符号检验。两侧的题面、重复轮次与输出上限均需一致。排除调用包含未完成的一侧及其配对请求，无胜负时不计算 p 值。');
 if(r.meta.parent){
   let base=runs.find(x=>x.meta.id===r.meta.parent);
   if(base){
     let pairs=r.rows.filter(x=>x.ref!=null).map(x=>[x,base.rows.find(a=>a.seq===x.ref)]).filter(x=>x[1]);
     const result=x=>x.flags.length?x.flags.join('、'):x.score.pass===true?'通过':'已返回';
     if(pairs.length)out+=box('原题复测记录',table(['型号','原题','原结果','复测','复测结果'],pairs.map(([x,y])=>[esc(x.requested),view(base.meta.id,y.seq,y.case),esc(result(y)),view(k,x.seq),esc(result(x))])),link(base.meta.id,'calls','原批次'),'复测会优先覆盖有异常的题目，汇总通过率不能直接与完整题组对比。')
   }
 }
 let ctx=r.rows.some(x=>x.kind==='context')?r:runs.find(x=>x.rows.some(y=>y.kind==='context'));
 if(ctx){
   let sorted=ctx.rows.filter(x=>x.kind==='context').sort((a,b)=>a.size-b.size||b.role.localeCompare(a.role));
   out+=box('长上下文 · 三位置召回',table(['档位','请求型号','正文 Token','上报输入','前段','中段','后段','召回','原题'],sorted.map(x=>[
       esc(x.case),esc(x.requested),fmt(x.local_in),fmt(x.reported_in),...[0,1,2].map(i=>x.score.hits?pill((x.score.hits[i]?'✓ ':'× ')+dec(x.positions[i],1)+'%',x.score.hits[i]?'good':'warn'):'—'),
       x.score.recall==null?'—':x.score.recall+'%',view(ctx.meta.id,x.seq)
   ])),link(ctx.meta.id,'calls',when(ctx.meta.started)),'NVIDIA RULER 多值检索，位置按正文中的 Token 比例计算。128K 档使用 127,800 个正文 Token，预留消息和回复开销。每档一次请求，三个位置。')
 }
 let rr=r.rows.filter(x=>x.kind==='reason');
 if(rr.length)out+=box('高低推理档 · 相同题目',table(['题号','低档判分','高档判分','低档推理量','高档推理量','低档 / 高档总输出','原始记录'],set(rr.map(x=>x.case)).map(c=>{
   let pair=['low','high'].map(ef=>rr.find(x=>x.case===c&&x.effort===ef));
   return [esc(c),...pair.map(x=>!x?'—':x.finish==='length'?pill('触达上限','warn'):!x.complete?pill('未完成','gray'):x.score.pass?pill('通过','good'):pill('未通过','warn')),...pair.map(x=>fmt(x?.reasoning)),pair.map(x=>fmt(x?.reported_out)).join(' / '),pair.map(x=>x?view(k,x.seq):'—').join('　')]
 })),'','已发送 reasoning_effort，平台是否按所选档位执行无法直接观测。推理量为平台上报值。');
 let ol=r.rows.filter(x=>x.kind==='output');
 if(ol.length)out+=box('结构化输出长度',table(['请求型号','要求元素数','连续正确前缀','首个缺失位置','上报输出','停止原因','核对'],ol.map(x=>[esc(x.requested),fmt(x.score.expected),fmt(x.score.prefix),fmt(x.score.first_missing),fmt(x.reported_out),esc(x.finish),view(k,x.seq,x.score.pass?'完成':'查看')])));
 return out
}
function tokens(){
 let list=runs.filter(x=>Object.keys(x.fits).length||x.meta.plan==='echo'||x.output_fit.length);
 let r=list.find(x=>x.meta.id===id)||list[0];
 let out=title('Token 计量','用本地分词器重算正文与可见回答，独立记录缓存量和上报的推理量。',list.length?select(list,r.meta.id):'');
 let echo=r?.meta.plan==='echo'||r?.output_fit.length?r:runs.find(x=>x.meta.plan==='echo');
 if(echo)out+=echoResults(echo);
 if(r&&!Object.keys(r.fits).length)r=list.find(x=>Object.keys(x.fits).length);
 if(r&&Object.keys(r.fits).length){
    let f=r.fits.T||Object.values(r.fits)[0];
    out+=stats(stat('定长输入样本',sum(Object.values(r.fits),'n'),'中文 / 英文 / 代码'),stat('目标输入斜率 a',dec(f.a,5),'95% 区间 '+dec(f.lo,4)+' – '+dec(f.hi,4)),stat('固定偏移 b',dec(f.b,2),'单位为 Token'),stat('目标放大偏差',pct(f.a-1),'按斜率相对 1 计算'));
    let shared=Object.entries(r.fits);
    out+=box('输入量回归 · 上报量 = a × 正文量 + b',table(['请求型号','样本','斜率 a','截距 b','斜率 95% 区间','观察'],shared.map(([key,x])=>[
      esc(r.meta.channels[key].model),x.n,dec(x.a,5),dec(x.b,3),dec(x.lo,5)+' – '+dec(x.hi,5),x.flag?pill('需检查比例差异','warn'):pill('未触发放大阈值','good')
    ])),link(r.meta.id,'calls',when(r.meta.started)),'至少 8 个可比样本且斜率区间下限高于 1.01 时提示复核。固定开销可能包含角色和消息格式。区间只反映本组回归残差。');
    out+='<div class="halves">'+shared.map(([key,x])=>box(esc(r.meta.channels[key].model)+' · 输入差分',table(['语料','正文','上报','差额','相邻斜率','原始记录'],x.points.map(p=>[esc(p.lang),fmt(p.x),fmt(p.y),fmt(p.offset),dec(p.slope,3),view(r.meta.id,p.seq)])),pill(r.meta.channels[key].encoding,'gray'))).join('')+'</div>'
 }
 const all=set(rows.filter(x=>x.ok).map(x=>x.requested));
 out+=box('全部批次 · 可见输出复算',table(['请求型号','响应数','可比较','差额为零','差额中位数','不可比较','上报缓存','差额 × 次数'],all.map(m=>{
   const rs=rows.filter(x=>x.ok&&x.requested===m);
   const ds=rs.map(x=>x.visible_delta).filter(nonempty).sort((a,b)=>a-b),n=ds.length;
   const med=n?(ds[Math.floor(n/2)]+ds[Math.floor((n-1)/2)])/2:null;
   return [esc(m),rs.length,n,ds.filter(x=>!x).length,fmt(med),rs.length-n,fmt(sum(rs,'cached')),set(ds).map(v=>v+' × '+ds.filter(x=>x===v).length).join('　')||'—']
 })),'','差额 = 上报总输出 − 上报推理量 − 本地可见文本。分词器或用量拆分不明确时跳过。固定差额可能包含控制标记，无法独立复算隐藏推理或判定实扣。');
 const issues=rows.filter(x=>x.flags.some(f=>['推理量超过输出','可见输出差额','总量不等于输入加输出','输入量偏差','缺少用量','缓存量超过输入'].includes(f)));
 out+=box('用量复核清单',issues.length?table(['时间','请求型号','题目','上报输出','上报推理','本地可见','差额','原始记录'],issues.map(x=>[when(x.started),esc(x.requested),esc(x.case),fmt(x.reported_out),fmt(x.reasoning),fmt(x.local_out),fmt(x.visible_delta),view(x.rid,x.seq,x.flags.at(-1))])):empty('本批没有触发复核的用量记录'),pill(issues.length+' 条',issues.length?'warn':'gray'));
 return out
}
function calls(){
 let r=runs.find(x=>x.meta.id===id),rid=r?.meta.id||'';
 let out=title('请求明细',r?name(r)+'　·　'+esc(rid)+'　·　'+esc(endpoint(r)):'所有本机批次，可展开原始提示、回答和 usage。',r?runTools(r):'');
 if(r){
   let retest=r.verified&&r.rows.some(x=>x.flags.length);
   out+=`<div class="row" style="margin-bottom:14px">${r.verified?pill('签名通过','good'):pill('运行中')} ${esc(r.state.reason||'')} ${r.meta.parent?link(r.meta.parent,'calls','原批次'):''} ${r.fingerprint||r.bank?link(rid,'identity','指纹比对'):''} ${r.capabilities.length?link(rid,'skills','能力判分'):''} ${Object.keys(r.fits).length||r.output_fit.length?link(rid,'tokens','计量回归'):''} ${['blind','monitor','calibrate'].includes(r.meta.plan)?link(rid,'trial','概率盲测'):''} ${r.verified&&['lottery','watch','plain','blind','monitor','fingerprint'].includes(r.meta.plan)?link(rid,'reuse','离线复算'):''} ${retest?`<button data-retest="${rid}">复测关联题组</button>`:''}</div>`
 }
 const kinds=set(rows.map(x=>x.kind)),mods=set(rows.map(x=>x.requested));
 const options=(name,items,any)=>`<select aria-label="${any}" data-filter="${name}">${opt('',any,filters[name])}${items.map(([k,v])=>opt(k,v,filters[name])).join('')}</select>`;
 return out+`<div class="card"><div class="filters"><select id="pick" aria-label="选择批次">${opt('','全部批次',rid)}${runs.map(b=>opt(b.meta.id,when(b.meta.started)+' · '+name(b),rid)).join('')}</select>
 ${options('kind',kinds.map(k=>[k,types[k]]),'全部任务')}${options('model',mods.map(m=>[m,m]),'全部型号')}
 ${options('state',[['flag','需复核'],['failed','请求失败'],['reason','推理超过输出'],['delta','可见输出差额'],['length','触达上限'],['wrong','未通过'],['pass','通过']],'全部状态')}
 <input id="search" aria-label="搜索题号" placeholder="搜索题号或序号" value="${esc(filters.q||'')}"><small id="total"></small></div><div id="results"></div></div>`
}
function filterTable(){
 let list=rows.filter(x=>{
    if(id&&x.rid!==id||filters.kind&&x.kind!==filters.kind||filters.model&&x.requested!==filters.model)return false;
    if(filters.q&&!(x.case+' #'+x.seq).toLowerCase().includes(filters.q.toLowerCase()))return false;
    return !filters.state||({flag:x.flags.length,failed:!x.ok,reason:x.flags.includes('推理量超过输出'),delta:x.flags.includes('可见输出差额'),length:x.finish==='length',wrong:x.complete&&x.score.pass===false,pass:x.complete&&x.score.pass===true})[filters.state];
 });
 const size=35,max=Math.max(1,Math.ceil(list.length/size));page=Math.min(max-1,Math.max(0,page));
 $('#total').textContent=list.length+' 条';
 let line=x=>[view(x.rid,x.seq),when(x.started),esc(types[x.kind])+(x.effort?' · '+esc(x.effort):''),esc(x.case),`<small>${esc(x.role)}</small> ${esc(x.requested)}`,esc(x.http),dec(x.ms/1000,2)+'s',fmt(x.reported_in),fmt(x.reported_out),fmt(x.reasoning),fmt(x.local_out),x.flags.length?x.flags.map(f=>pill(f,x.ok?'warn':'bad')).join(' '):x.score.pred?markPrediction(x.score.pred):x.complete&&x.score.pass?pill('通过','good'):x.score.choice?pill(x.score.choice):pill('已返回','good')];
 $('#results').innerHTML=(list.length?table(['序号','调用时间','任务','题目','角色与型号','HTTP','耗时','输入','输出','推理','可见','记录状态'],list.slice(page*size,(page+1)*size).map(line)):empty('没有符合条件的记录'))+`<div class="panelTitle"><small>点击序号查看每次实际请求</small><div class="row"><button data-page="-1" ${page<1?'disabled':''}>上一页</button>${page+1} / ${max}<button data-page="1" ${page+1===max?'disabled':''}>下一页</button></div></div>`
}

const pretty=x=>'<pre>'+esc(typeof x==='string'?x:JSON.stringify(x,null,2))+'</pre>';
const dialogHeader=(s)=>`<div class="panelTitle"><h2>${esc(s)}</h2><button aria-label="关闭" data-close class="close">×</button></div>`;
function show(d,html){
 d.innerHTML=html;if(!d.open)d.showModal();d.scrollTop=0
}
async function openEvent(val){
 let [rid,seq]=val.split(':'),e=await api('/api/event?id='+rid+'&seq='+seq),r=e.record;
 let t=r.task,u=r.response?.usage;
 let base=runs.find(x=>x.meta.id===rid);
 let next=runs.filter(x=>x.meta.parent===rid).flatMap(x=>x.rows.filter(y=>y.ref===r.seq).map(y=>view(x.meta.id,y.seq,'复测 #'+y.seq)));
 let lines=[['请求型号',r.request.model],['响应型号',r.model],['调用地址',base.meta.channels[t.role].url],['响应 ID',r.response?.id],['请求 ID',r.request_id||null],['时间',r.started],['HTTP / 耗时',fmt(r.http)+' / '+r.ms+' ms'],['停止原因',r.finish],['分词器',r.encoding],['正文 / 可见输出',fmt(r.local_in)+' / '+fmt(r.local_out)],['输出差额',fmt(r.visible_delta)],['费用估算',r.cost==null?'未知':'¥ '+dec(r.cost,7)]];
 const params={...r.request};delete params.messages;
 show($('#drawer'),dialogHeader('#'+r.seq+'　'+t.case)+`<div class="pad"><div class="row">${pill(roles[t.role])}${pill(types[t.kind],'gray')}${t.retest&&base.meta.parent?view(base.meta.parent,t.retest,'原始调用'):''}${next.join(' ')}${base.verified?`<button class="link" data-identical="${rid}:${r.seq}">同参问答 · 免费</button><button class="link" data-retest="${rid}:${r.seq}">原参数复测 · 付费</button>`:''}</div>
 <h3>可见回答</h3>${pretty(r.answer||(r.ok?'未返回可见正文':r.error))}
 ${r.response?.logprobs?'<details><summary>首个 Token 与候选对数概率</summary>'+pretty(r.response.logprobs.content?.[0])+'</details>':''}
 <h3>上游用量字段</h3>${pretty(u??(!r.ok?r.response:'接口未提供'))}
 <details open><summary>评分与参考值</summary>${pretty({score:r.score,expected:t.expected,positions:t.positions,previous_cap:t.previous_cap})}</details>
 <details><summary>完整请求文本和参数</summary>${pretty(params)}${pretty(r.request.messages[0].content)}</details>
 ${table(['记录字段','实际值'],lines.map(([a,b])=>[a,'<div class="wrap">'+esc(b)+'</div>']))}
 <details><summary>本地签名与哈希链</summary>${pretty({batch:rid,sha256:e.hash,previous:r.prev,ed25519:e.sig,public_key:base.meta.pub})}</details>
 </div>`)
}
const planDesc={echo:'8 档可见输出长度 × GPT-4.1 nano、GPT-5 nano。16 次真实回显，分开估算固定开销和按比例差异。',quick:'24 条定长输入与 4 条数学请求',fingerprint:'12 题 × 6 轮 × 3 组，共 216 次',bank:'3 条随机数字指纹题，使用 Dubias 离线评分',matched:'3 条 MiMo 公开同题对照，匹配第三方历史样本',capacity:'128 次调用，覆盖计量、数学、代码、指令、推理、数值和长输出',context:'7 档长度 × 两款模型。最长正文 127,800 Token',reason:'8 道 GSM8K，随机交错发送高低档各一次',meter:'3 类语料 × 4 档长度 × 2 个型号',all:'361 次调用，包含能力、计量、长上下文、三组指纹和 Dubias',retest:'只复测原批次中需复核的题目及配对样本。截断的题目会提高输出预算。'};
function create(val=''){
 let [parent,seq]=val.split(':');
 const modal=$('#modal');
 let plans=parent?['retest']:['quick','fingerprint','matched','bank','meter','echo','reason','capacity','context','all'];
 show(modal,dialogHeader(parent?'复测原始请求':'新建检测')+`<div class="pad"><label>检测方案<select id="plan">${plans.map(p=>opt(p,titles[p],plans[0])).join('')}</select></label>
 <div class="alert gray" id="desc"></div>
 <p class="note">已有问答可直接复用。<a href="#reuse" id="noBill">转到离线复算，不产生费用 →</a></p>
 <label id="chooseSet">目标 T 和对照 B<select id="preset">${Object.entries(data.profiles).map(([k,p])=>opt(k,p.T+'  /  '+p.B,'default')).join('')}</select></label>
 <p class="note" id="profileInfo"></p>
 <div class="lineItem"><span>调用渠道</span><code>${esc(data.endpoint)}</code></div>
 <div class="lineItem"><span>费用预留上限</span><strong id="limit"></strong></div>
 <p class="note">使用本机专用密钥发送真实请求，可能产生费用。按请求长度与最大输出预留，实际扣费以渠道账单为准。</p>
 <div class="actions"><button data-close>取消</button><button id="send" class="primary">确认并发起调用</button></div><p id="error" class="red"></p></div>`);
 const update=()=>{
    let plan=$('#plan').value;
    const single=['matched','bank','reason','retest','echo'].includes(plan);
    $('#chooseSet').hidden=single;
    if(single)$('#preset').value='default';
    const sel=$('#preset').value;
    $('#limit').textContent='¥ '+dec(data.prices[sel][plan],plan==='echo'?3:2);
    let notes=[];
    if(['all','fingerprint'].includes(plan))notes.push('基线 A 与目标同渠道同型号，单独采样。');
    if(['matched','bank','all'].includes(plan))notes.push('数字指纹使用 MiMo V2.6 Flash。');
    if(['reason','capacity','all'].includes(plan))notes.push('推理档位使用 GPT-5 nano。');
    const over=plan==='all'&&sel==='tier';
    if(over)notes.push('该组合全套预留超过 2 元，请分项运行。');
    $('#profileInfo').textContent=notes.join(' ');
    $('#send').disabled=over;
    $('#desc').textContent=seq?'按原参数重发第 '+seq+' 条请求，另存一个批次。':planDesc[plan]
 };
 $('#noBill').onclick=()=>{modal.close();$('#drawer').close()};
 $('#plan').onchange=$('#preset').onchange=update;update();
 $('#send').onclick=async()=>{
   $('#send').disabled=true;
   try{
    await api('/api/start',{confirmed:true,plan:$('#plan').value,parent,seq:seq?Number(seq):null,preset:$('#preset').value,expand:!seq});
    modal.close();$('#drawer').close();location.hash='#home';toast('已提交，预算预检通过后开始调用');await refresh(true)
   }catch(e){$('#error').textContent=e.message;$('#send').disabled=false}
 }
}
function render(){
 const [m,r]=location.hash.slice(1).split('/');
 mode=Object.hasOwn(tabs,m)?m:'home';id=r&&runs.some(x=>x.meta.id===r)?r:'';
 $('nav').innerHTML=Object.entries(tabs).map(([k,t])=>`<a href="#${k}" class="${k===mode?'sel':''}">${t}</a>`).join('');
 const job=data.job||{}, busy=job.active||runs.some(x=>!x.verified);
 $('#new').disabled=busy;
 let note=(data.bad?.length?`<div class="alert bad">以下批次未能解析或验签，已从统计中排除　${esc(data.bad.join(', '))}</div>`:'')+(job.error?`<div class="alert bad">${esc(job.error)}</div>`:'');
 if(busy)note+=`<div class="alert gray">正在采集，页面会自动更新。 ${runs.filter(x=>!x.verified).map(x=>link(x.meta.id,'calls',name(x)+' '+x.rows.length+'/'+x.meta.planned)).join('　')}</div>`;
 app.innerHTML=note+({home,reuse:reuseView,trial:experimentView,identity,skills,tokens,calls})[mode]();
 if(mode==='calls')filterTable();
}
async function refresh(force=false){
 if(updating)return;
 updating=true;
 try{
  let a=await api('/api/snapshot');
  const sig=JSON.stringify([a.runs.map(x=>[x.meta.id,x.rows.length,x.verified]),a.job,a.bad]);
  data=a;runs=a.runs;rows=runs.flatMap(x=>x.rows.map(y=>({...y,rid:x.meta.id}))).sort((a,b)=>b.started.localeCompare(a.started));
  $('#online').innerHTML='<i></i>本地运行';
  if(force||sig!==signature){signature=sig;render()}
 }catch(e){$('#online').textContent='连接异常';toast(e.message);if(!runs.length)app.innerHTML=empty('读取失败，请检查本机服务。')}
 finally{updating=false}
}
document.addEventListener('change',e=>{
 const t=e.target;
 if(t.id==='offlinePick')location.hash='#reuse/'+t.value;
 if(t.id==='pick'||t.id==='bankpick')location.hash='#'+mode+'/'+t.value;
 if(t.dataset.filter){filters[t.dataset.filter]=t.value;page=0;filterTable()}
});
document.addEventListener('input',e=>{if(e.target.id==='search'){filters.q=e.target.value;page=0;filterTable()}});
document.addEventListener('click',async e=>{
 let b=e.target.closest('button');
 if(!b)return;
 let d=b.dataset;
 try{
 if('close'in d)b.closest('dialog').close();
 else if(b.id==='new')create();
 else if(b.id==='refresh')await refresh(true);
 else if(d.identical)await showMatches(d.identical);
 else if(d.reuseblock)showBlocks(d.reuseblock);
 else if(d.plainset)showLetters(d.plainset);
 else if(d.vault==='recalc')await fetchVault(true);
 else if(d.vault==='backup')await makeCopy(b);
 else if(d.vault==='collect')await collectDialog();
 else if(d.study)newTrial();
 else if(d.stratum)showStratum(d.stratum);
 else if(d.event)await openEvent(d.event);
 else if(d.page){page+=Number(d.page);filterTable();window.scrollTo(0,0)}
 else if(d.retest)create(d.retest);
 else if(d.stop){await api('/api/stop',{id:d.stop});toast('已停止排队中的请求，等待当前调用结束')}
 else if(d.verify){
    let v=await api('/api/verify?id='+d.verify);
    show($('#modal'),dialogHeader('校验通过')+`<div class="pad">本机公钥已核对，共验证 ${v.verified} 条记录及批次封存签名。<h3>链尾 SHA-256</h3>${pretty(v.head)}<p class="note">此校验可发现本地证据变更，未使用第三方时间戳。</p></div>`)
 }else if(d.ref){
    let [rid,i]=d.ref.split(':'),ref=runs.find(x=>x.meta.id===rid).bank.matched[i];
    show($('#drawer'),dialogHeader('公开样本 · '+ref.model)+`<div class="pad">${pretty(ref)}</div>`)
 }
 }catch(err){toast(err.message)}
});
for(const d of document.querySelectorAll('dialog'))d.addEventListener('click',e=>{if(e.target===d&&(e.clientX<d.getBoundingClientRect().left||e.clientX>d.getBoundingClientRect().right||e.clientY<d.getBoundingClientRect().top||e.clientY>d.getBoundingClientRect().bottom))d.close()});
function route(){
 let state=location.hash.split('/')[2]||'';
 filters={state};page=0;if(data.csrf)render();window.scrollTo(0,0)
}
window.onhashchange=route;
window.addEventListener('DOMContentLoaded',()=>{route();refresh(true)});
setInterval(()=>{if(data.job?.active||runs.some(x=>!x.verified))refresh()},3500);
setInterval(()=>{if(document.visibilityState==='visible')refresh()},30000);
