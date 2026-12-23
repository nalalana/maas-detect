'use strict';
const taskName={challenge:'双信号复核 · 40 次',calibrate:'重采双模型参考',short:'小规模盲测',blind:'完整盲测',monitor:'单路检测 · 20 次',monitor100:'单路检测 · 100 次'};
const trialNames={strong:'跨题命中 B',screen:'单题命中 B',quiet:'未见 B 信号',unknown:'参考未覆盖',review:'异常待复查',insufficient:'证据不足'};
const matchName={A:'接近 A',B:'接近 B',U:'参考外','?':'不可判'};
const markPrediction=x=>pill(matchName[x]||matchName['?'],x==='A'?'good':x==='B'?'':x==='U'?'warn':'gray');
const coverageName={outside:'分布不相容',uncovered:'参考未覆盖',insufficient:'样本不足',compatible:'未触发拦截'};
const intervalStr=v=>v?(pct(v[0])+' – '+pct(v[1])):'—';
function itemTag(t){return pill(trialNames[t]||'不可判',t==='quiet'?'good':t==='strong'?'':t==='insufficient'?'gray':'warn')}
function roleCaption(b,c,n){
 if(c)return (b?'B '+pct(b/n)+' + ':'')+'C '+pct(c/n);
 if(!b)return '纯 A';
 if(b===n)return '纯 B';
 return 'B 占 '+pct(b/n)
}
function richInfo(t){
 const spec=t.meta.channels, b=t.meta.bank||t.selection;
 if(!b)return '';
 return `<div class="cal-note"><span>${pill('A','good')} ${esc(b.sources.A.model)}</span><span>${pill('B')} ${esc(b.sources.B.model)}</span>${t.meta.plan==='blind'?'<span>'+pill('C','warn')+' '+esc(spec.C.model)+' · 未参与参考选题</span>':''}${t.meta.plan==='monitor'?'<span>'+pill('T','gray')+' '+esc(spec.T.model)+'</span>':''}<small>${esc(b.version)}${t.evaluation?.secondary?' · 双信号 '+(t.evaluation.secondary.kind==='prospective'?'已锁定':'回查'):''}</small></div>`
}
function experimentView(){
 const list=runs.filter(r=>['blind','monitor','calibrate'].includes(r.meta.plan));
 const x=list.find(r=>r.meta.id===id)||list[0];
 const busy=data.job?.active||runs.some(r=>!r.verified);
 let out=title('概率指纹盲测','比较相同题目下四个候选答案的概率，检测时不读取型号、费用或时延。',(x?select(list,x.meta.id):'')+`<button data-study="1" class="primary" ${busy?'disabled':''}>发起实验</button>`);
 if(!x)return out+empty('尚无概率参考，请使用发起实验。')+historyReview();
 let uid=x.meta.id,z=x.evaluation,b=x.meta.bank||x.selection;
 out+=richInfo(x);
 if(x.review_error)out+=`<div class="alert bad">${esc(x.review_error)}</div>`;
 if(!x.verified||x.state.status!=='finished'){
   out+=box(x.verified?'该批已停止':'已完成 '+fmt(x.rows.length)+' / '+fmt(x.meta.planned),`<div class="pad">${bar(x.rows.length/x.meta.planned)} · 完成并验签后统一核对路由</div>`,link(uid,'calls','查看进度'))
 }
 if(z&&z.strata){
    const control=z.strata.filter(o=>!o.b&&!o.c),zero=sum(control,'k'),eligible=z.compare.pred;
    const cost=sum(x.rows,'cost'),c=z.matrix.C,bm=z.matrix.B;
    const stratum=(u,kind)=>`<strong>${u[kind]} / ${u.k}</strong> <small class="block">${intervalStr(u[kind+'_ci'])}</small>`;
    out+=stats(stat('已核对分组',z.blocks.length,fmt(z.used)+' / '+fmt(x.rows.length)+' 条可判 · 估算 ¥ '+dec(cost,4)),
        stat('已知 A、B 判对',eligible.n?eligible.hits+' / '+fmt(eligible.n):'—','误判 '+eligible.errors+' 条 · 拒判 '+eligible.rejected+' 条'),
        stat('C 判为参考外',c.U+' / '+fmt(c.A+c.B+c.U+c['?']),'误归 A 或 B 共 '+(c.A+c.B)+' 条 · 不可判 '+c['?']+' 条'),
        zero?stat('初版 · 纯 A 跨题误报',sum(control,'strong')+' / '+zero,'初筛命中 B 共 '+sum(control,'screen')+' 组'):stat('B 正确识别',bm.B+' / '+fmt(bm.A+bm.B+bm.U+bm['?']),'本批无纯 A 对照，无法计算误报率'));
    if(z.secondary?.kind==='prospective')out+=twoSignals(x);
    out+=box('初版规则 · 按指定路由比例核对',table(['预先分配','每组请求','有效 B / 指定 B','初筛命中 B','跨题命中 B','判为参考外','证据不足','查看'],
        z.strata.map((u,i)=>[roleCaption(u.b,u.c,u.n),u.n+' × '+u.k+' 组',u.b?u.usable_b+' / '+u.b*u.k:'—',stratum(u,'screen'),stratum(u,'strong'),stratum(u,'unknown'),u.insufficient,`<button class="link" data-stratum="${uid}:${i}">展开</button>`])),
        link(uid,'calls','全部调用 →'),'各项显示组数与 95% Wilson 区间。每组含固定数目的随机路由，窗口内的请求顺序打散。标记依据为本机请求型号，无法验证供应商内部权重。组数少，区间仅供参考。');
    out+=`<div class="alert gray">初筛包含跨题命中。出现一条 B 信号即计入初筛，至少两道不同题命中 B 记为跨题命中。至少两题落在参考范围外、且这类回答达到 10% 时优先标为参考外。不可判超过 10% 的组列为证据不足。参考外和证据不足的组不计入初筛。单条 B 或第三型号样本不足以跨题确认。</div>`;
    if(z.secondary?.kind==='retrospective')out+=twoSignals(x);
    out+=`<div class="halves">${box('单次判别 · 逐条核对',table(['请求型号','接近 A','接近 B','参考外','不可判'],Object.entries(z.matrix).map(([key,d])=>[pill(key),d.A,d.B,d.U,d['?']])),'','C 是未参与训练的型号。C 判为 A 或 B 代表错误归类。不可判含接口失败与概率字段缺失。')}
      ${box('相同回答 · 两种判别方法',table(['使用的信号','判对','误判','拒判','判对 / 总数'],['letter','pred'].map(k=>{const d=z.compare[k];return [k==='letter'?'单字母':'候选概率',d.hits,d.errors,d.rejected,d.hits+' / '+d.n]})),'','比较范围为两种方法可共用的 A、B 请求。单字母并列时拒判，概率指纹离两边都远时拒判。')}</div>`;
    const d=z.changes;
    out+=`<div class="alert gray">对照同一批请求，概率法新增判对 <b>${d.gain}</b> 条，其中 ${d.errors_fixed} 条来自纠正误判、${d.ties_resolved} 条来自解决字母并列。另有 ${d.loss} 条从原先判对变成误判或拒判。</div>`;
    const pos=z.strata.filter(o=>o.b>0);
    out+=box('初版规则 · 漏检与误报复查',table(['指定比例','每组请求','组数','B 分布在至少两题','命中真实 B','跨题命中真实 B','跨题命中但依据不足'],pos.map(o=>[roleCaption(o.b,o.c,o.n),o.n,o.k,o.possible,o.matched_screen,o.supported,o.strong-o.supported])),'','按实际请求复查初筛与跨题命中。若同组中 B 请求都集中在一道题，无法通过两题交叉确认。末列为已报跨题命中、但无法在两道不同题上核实 B 的组数。');
    out+=box('分题表现',table(['题号','字母法判对','概率法判对','概率误判','概率拒判','第三型号拒判 / 请求'],z.question_stats.map(o=>[esc(o.case),o.letter.hits+' / '+o.letter.n,o.pred.hits+' / '+o.pred.n,o.pred.errors,o.pred.rejected,o.rejected_c+' / '+o.c])),
      pill('分组计划与盲判已复核','good'),'开测前锁定题目与规则，签名记录每条判别，收齐后复算并按分组核对。响应型号字段与请求前缀不符 '+z.model_field_mismatches+' 条。');
 }
 if(z&&!z.strata){
    const f=z.blocks[0];
    out+=stats(stat(z.secondary?'初版判别':'本轮判别',itemTag(f.status),'按行为信号分类'),stat('接近参考 A',f.a,'共 '+f.n+' 次调用'),stat('接近参考 B',f.b,f.b_questions+' 道不同题'),stat('参考外',f.unknown,'另有 '+f.missing+' 条不可判'));
    if(z.secondary)out+=box('双信号复核',`<div class="pad">${signalDetail(z.secondary.tests[0])}</div>`,link(z.secondary.control,'trial','对照批次 →'));
    out+=box('待测线路 · 概率指纹',table(['题目','答案','到 A 距离','到 B 距离','判别','证据'],x.rows.map(y=>[esc(y.case),esc(y.score.choice),dec(y.score.da),dec(y.score.db),markPrediction(y.score.pred),view(uid,y.seq)])),
        link(uid,'calls','全部调用 →'),'上游可改变概率字段或采样配置，判别用于发现异常，不能直接认定换模或推算真实混入率。')
 }
 if(b&&!x.review_error){
    let list=Object.entries(b.items).sort((a,c)=>c[1].quality-a[1].quality);
    out+=box('根据参考样本自动选题',table(['题号','A / B 样本','中心距离','A 最大波动','B 最大波动','选题分值','状态'],list.map(([k,q])=>[esc(k),q.A.n+' / '+q.B.n,dec(q.gap,2),dec(q.A.spread,2),dec(q.B.spread,2),dec(q.quality,2),q.selected?pill('入选','good'):pill('未入选','gray')])),
      link(x.meta.reference||uid,'calls','参考样本 →'),'使用 4 个选项的相对对数概率，尾部截到 −12。按中心距离除以 1 与两组最大波动之和排序，在距离至少 3、分值至少 1.40 的题中取前 5 道。阈值为探索性规则。')
 }
 return out+historyReview()
}
function historyReview(){
 if(!data.history?.length)return '';
 return box('早期字母指纹 · 第三型号回查',table(['参考 A / B','留出请求型号','有效数','未覆盖回答','原算法系数','新规则'],
 data.history.map(h=>[h.models.slice(0,2).map(esc).join(' / '),link(h.sources[2].id,'calls',h.models[2])+' '+(h.other?pill('第三型号','warn'):pill('已知型号','gray')),h.n,h.unseen,pct(h.original_alpha),pill(coverageName[h.status],h.status==='compatible'?'gray':'warn')])),
 pill('历史回查','gray'),'用原始整组回答复查旧算法。原系数是双来源拟合值。对候选覆盖不足的题组暂停估计。这些数据参与了规则设计，未计入新盲测。')
}
function showStratum(input){
 const [rid,i]=input.split(':'),r=runs.find(x=>x.meta.id===rid),v=r.evaluation,s=v.strata[i];
 const blocks=v.blocks.filter(b=>b.n===s.n&&b.true_c===s.c&&b.true_b===s.b);
 show($('#drawer'),dialogHeader(roleCaption(s.b,s.c,s.n)+' · '+s.k+' 组')+`<div class="pad"><p class="note">先判定，再核对。点击序号查看真实响应及概率。分组编号随机生成。</p>${blocks.map((g,j)=>{
   const extra=v.secondary?.tests.find(t=>t.code===g.code);
   const seqs=g.seqs.map(n=>r.rows.find(u=>u.seq===n));
   return `<details ${j===0?'open':''}><summary>第 ${j+1} 组　初版 ${itemTag(g.status)}　B 信号 ${g.b} 条 / ${g.b_questions} 题　指定 B 覆盖 ${g.assigned_questions} 题　参考外 ${g.unknown} 条</summary><p class="note">${esc(g.code)} · 费用估计 ¥ ${dec(g.cost,5)} · 不可判 ${g.missing} 条</p>${extra?signalDetail(extra):''}${table(['序号','题目','指定路由','盲判','距 A','距 B'],seqs.map(y=>[view(rid,y.seq),esc(y.case),y.role,markPrediction(y.score.pred),dec(y.score.da,2),dec(y.score.db,2)]))}</details>`
 }).join('')}</div>`)
}
function newTrial(){
 const refs=runs.filter(x=>x.selection&&x.verified&&!x.meta.custom),modal=$('#modal');
 const prior=ref=>runs.find(r=>r.meta.reference===ref&&r.evaluation?.secondary?.kind==='retrospective');
 const menu=refs.length?['monitor','monitor100','short','blind','challenge','calibrate']:['calibrate'];
 show(modal,dialogHeader('发起概率检测')+`<div class="pad"><label>检测方式<select id="typeTrial">${menu.map(k=>opt(k,taskName[k],menu[0])).join('')}</select></label>
 <label id="baseline">已验签参考<select id="refTrial">${refs.map(x=>opt(x.meta.id,when(x.meta.started)+' · '+x.selection.selected.length+' 道入选',refs[0]?.meta.id)).join('')}</select></label>
 <label id="targetTrial">待测型号<select id="modelTrial">${['tier','default','reverse'].map(k=>opt(k,data.profiles[k].T,'tier')).join('')}</select></label>
 <div class="alert gray" id="description"></div><div class="lineItem"><span>本轮预留上限</span><b id="priceTrial"></b></div><p class="note">使用本机密钥调用 AGICTO，产生实际费用。候选模型为 GPT-4.1 mini 与 nano。盲测另使用 GPT-4o mini 检验未知型号拒判。</p>
 <div class="actions"><button data-close>取消</button><button id="runTrial" class="primary">确认并发起调用</button></div><p id="trialError" class="red"></p></div>`);
 const update=()=>{
   let k=$('#typeTrial').value;
   const control=prior($('#refTrial').value);
   $('#runTrial').disabled=k==='challenge'&&!control;
   $('#baseline').hidden=k==='calibrate';
   $('#targetTrial').hidden=!k.startsWith('monitor');
   $('#description').textContent=({challenge:control?'40 次调用。一组含 20% B 与 80% C，另一组含 30% A 与 70% B。开测前固定参考和双信号规则。':'此参考缺少完整盲测，无法复核。',calibrate:'144 次真实采样，从 12 道题中重新选择参考题目。',short:'共 80 次。四组分别指定纯 A、10% B、纯 B 和纯 C。',blind:'共 1,160 次。42 组随机分配，包含低比例混入、整批切换与第三型号。',monitor:'20 次调用所选型号。只分析行为信号，未预设混入。',monitor100:'100 次调用所选型号，用于扩大同一时段样本。'})[k];
   if(control&&(k.startsWith('monitor')||k==='challenge'))$('#description').textContent+=' 双信号对照取自 '+control.meta.id+'。';
   $('#priceTrial').textContent='¥ '+dec(data.trial_limits[k],k==='challenge'?3:2)
 };
 update();$('#typeTrial').onchange=$('#refTrial').onchange=update;
 $('#runTrial').onclick=async()=>{
   $('#runTrial').disabled=true;
   try{
    await api('/api/start',{confirmed:true,plan:$('#typeTrial').value,ref:$('#refTrial').value,control:prior($('#refTrial').value)?.meta.id||'',preset:$('#modelTrial').value});
    modal.close();location.hash='#trial';await refresh(true)
   }catch(e){$('#trialError').textContent=e.message;$('#runTrial').disabled=false}
 }
}


function echoResults(run){
 const out=run.output_fit, uid=run.meta.id;
 const prompt='对完成的纯文本回答独立分词，使用实际可见长度拟合，回显不准确的回答仍按实际文本计量。净上报量等于总输出扣除上报推理量。差额可能包含控制标记。区间仅描述本批回归残差。';
 const detail=out.map(o=>{
   const f=o.fit, how=f?(f.flag?pill('需复核比例差异','warn'):pill('未触发放大阈值','good')):pill('长度跨度或数量不足','gray');
   return [esc(o.model),o.points.length+' / '+(o.points.length+o.excluded),o.points.filter(p=>p.correct).length,dec(f?.a,5),
     f?dec(f.lo,4)+' – '+dec(f.hi,4):'—',dec(f?.b,3),dec(f?.max_residual),how]
 });
 let title=box('输出回显 · 净上报量 = a × 可见长度 + b',out.length?table(['请求型号','可比较 / 请求','回显正确','斜率 a','斜率 95% 区间','截距 b','最大残差','观察'],detail):empty('等待可复算的完整回显。'),link(uid,'calls',when(run.meta.started)+' · 查看回显'),prompt);
 return title+'<div class="halves">'+out.map(o=>box(esc(o.model)+' · 输出差分',table(['要求','可见','净上报','差额','回显','原始记录'],o.points.map(p=>[p.wanted,p.observed,p.adjusted,p.offset,p.correct?pill('一致','good'):pill('不一致','warn'),view(uid,p.seq)])),pill(o.excluded+' 条排除','gray'))).join('')+'</div>'
}

function twoSignals(x){
 const z=x.evaluation,dual=z.secondary,old=dual.kind==='retrospective',uid=x.meta.id;
 const t=old?'双信号回查 · 原始样本':'双信号复核 · 新增样本';
 const note=old?'依据本轮结果设计的规则。复查纯对照组时剔除该组自身。回查结果不代表新样本检出率。':'在发送本批请求前锁定判别规则和对照批次。表中每个比例的组数很少。';
 return box(t,table(['指定路由','请求与组数','B 初筛','B 跨题命中','跨题命中真实 B','超出参考波动','两项同时触发','证据不足','查看'],z.strata.map((s,i)=>{
   const a=dual.strata[i],ratio=k=>a[k]+' / '+s.k;
   return [roleCaption(s.b,s.c,s.n),s.n+' × '+s.k+' 组',ratio('screen'),ratio('strong'),s.b?ratio('backed'):'—',ratio('outside'),ratio('joint'),a.insufficient,`<button class="link" data-stratum="${uid}:${i}">展开</button>`]
 })),old?pill('回查数据','gray'):link(dual.control,'trial','原盲测与对照 →'),note+' 逐题比较参考外频次与已知 A、B 的波动，至少两题超出阈值时单独告警。B 的命中仍保留。两项同时触发指 B 跨题命中且超出参考波动。')
}
function signalDetail(v){
 const flag=v.outside==null?'参考证据不足':v.outside?'超出参考波动':'未超出参考波动';
 return `<div class="cal-note"><b>双信号判别</b> ${itemTag(v.status)} ${pill(flag,v.outside?'warn':'gray')}<span>共 ${v.flagged} 题超出阈值</span></div>`+
    table(['题号','参考外 / 本组','A 对照','B 对照','校正 p 值'],v.metrics.map(a=>[esc(a.case),a.novel+' / '+a.n,a.A.join(' / '),a.B.join(' / '),a.flag?pill(dec(a.adjusted,5),'warn'):dec(a.adjusted,5)]))+
    '<p class="note">各列为参考外次数 / 可判次数。与 A、B 分别作单侧 Fisher 检验，取较大 p 值并按参考题数做 Bonferroni 校正。阈值 0.05。题间与重复请求可能相关，结果用于筛查。</p>'
}
