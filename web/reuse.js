'use strict';
let vaultData=null, vaultBusy=false, vaultError='', vaultStamp='';
const inventoryKey=()=>JSON.stringify(runs.filter(x=>x.verified).map(x=>x.meta.id));
async function fetchVault(force=false){
 if(vaultBusy)return;
 const stamp=inventoryKey();vaultBusy=true;vaultError='';
 if(force&&mode==='reuse')app.innerHTML=empty('正在重新验签并从原始回答计算…');
 try{
    vaultData=await api(force?'/api/recompute':'/api/reuse',force?{}:undefined);
    vaultStamp=stamp;
    if(force)toast('已从原始问答重新计算 · 未调用模型')
 }catch(e){vaultData=null;vaultError=e.message}
 finally{vaultBusy=false;if(mode==='reuse')render()}
}
async function makeCopy(button){
 button.disabled=true;
 try{
   const b=await api('/api/backup',{});
   vaultData.backup=b.path.split(/[\\/]/).pop();
   show($('#modal'),dialogHeader('备份已解压复验')+'<div class="pad">共 '+fmt(b.verified)+' 条记录。相同批次集合沿用已有备份。'+pretty(b.path)+'<p class="note">备份含原始请求与响应，请在本地保管。密钥文件不在备份内。</p></div>');
   if(mode==='reuse')render()
 }finally{button.disabled=false}
}
function reuseView(){
 const action=`<button data-vault="recalc" class="primary">重新验签并复算</button><button data-vault="backup">备份问答</button>`;
 let out=title('离线复算','读取本地已封存的原始问答。复算和备份均不发送模型请求。',action);
 if(vaultError)return out+empty(esc(vaultError));
 if(vaultBusy||!vaultData||vaultStamp!==inventoryKey()){
   if(!vaultBusy)fetchVault();
   return out+empty('正在读取已封存批次并校验签名…')
 }
 const z=vaultData,t=z.totals;
 if(!z.signed)return out+empty('尚无签名批次');
 out+=stats(stat('已验签请求',fmt(t.calls),z.signed+' 个本地批次 · '+fmt(t.failed)+' 次失败'),stat('已保存响应',fmt(t.responses),fmt(t.usage)+' 份用量 · '+fmt(t.empty)+' 份无可见正文'),stat('含候选概率',fmt(t.probabilities),'另有 '+fmt(t.responses-t.probabilities)+' 份无候选概率'),stat('当前复算费用','¥ 0','仅访问本机 · 无新采样'));
 if(z.updated_method?.length)out+='<div class="alert gray">以下批次按当前检测器版本重新计算，原样本未修改。'+z.updated_method.map(x=>link(x,'calls',x)).join('　')+'</div>';
 const experiments=z.experiments;
 const x=experiments.find(y=>y.id===id)||experiments.find(y=>y.id===z.sources?.reference)||experiments.at(-1);
 const selectedPlain=z.native?.groups.find(g=>g.id===id);
 if(selectedPlain)out+=nativeSection(z.native);
 if(x){
    const spec=z.sources.models;
    out+=`<div class="title"><div><h2>未知模型与低比例混入</h2><p>A　${esc(spec.A)}　　B　${esc(spec.B)}　　留出型号 C　${esc(spec.C)}</p></div><div class="actions"><select aria-label="复算批次" id="offlinePick">${experiments.slice().reverse().map(e=>{const r=runs.find(v=>v.meta.id===e.id);return opt(e.id,r?when(r.meta.started)+' · '+name(r):e.id,x.id)}).join('')}</select>${link(x.id,'calls','原始问答 →')}</div></div>`;
    out+=x.strata?routeReview(x):singleReview(x)
 }
 if(!selectedPlain&&z.native)out+=nativeSection(z.native);
 out+=samplingCoverage(z);
 out+=box('已验签问答库',table(['批次','检测','已保存请求','响应','缺少正文','失败','用量','候选概率','详情'],z.runs.map(r=>[link(r.id,'calls',r.id),esc(titles[r.plan]||r.plan),r.calls,r.responses,r.empty,r.failed,r.usage,r.probabilities,link(r.id,'calls','查看记录')])),pill(z.backup?'已有本机备份':'可备份','gray'),'按端点、型号、完整请求参数和题面精确匹配，共 '+z.unique_requests+' 种请求，其中 '+z.available+' 种已有成功响应。点开请求序号，再选择“同参问答”可查找重复试验。'+(z.backup?' 本机文件　backups/'+esc(z.backup):''));
 return out
}
function routeReview(x){
 const z=x.matrix,ns=k=>Object.values(z[k]).reduce((v,w)=>v+w,0);
 const matrix=table(['指定型号','请求数','接近 A','接近 B','参考外','不可判'],Object.keys(z).filter(k=>ns(k)>0).map(k=>[pill(k),ns(k),z[k].A,z[k].B,z[k].U,z[k]['?']]));
 const old=x.old;
 let out=`<div class="halves">${box('逐条识别',matrix,pill('离线重算','gray'),'先比对 A、B，拒判后再查第三型号库。指定型号来自请求参数，无法核实供应商内部权重。')}
 ${box('未知型号识别 · 参考外判定',table(['来源','初版','本次','含义'],Object.keys(z).filter(k=>ns(k)>0).map(k=>[pill(k),old?old[k].U+' / '+ns(k):'—',z[k].U+' / '+ns(k),k==='C'?'正确拒判':'误报参考外'])),'','保留候选对数概率的尾部。未进入前五的选项按区间计算。对照批次复算时排除正在检查的整组。历史回放参与了方法设计。')}</div>`;
 out+=box('按原始分组核对',table(['已指定的路由','每组请求','出现 B','跨题命中 B','跨题参考外','与 C 跨题相似','不可判组','查看'],x.strata.map((g,i)=>{
    const denom=a=>a+' / '+g.k;
    return [esc(roleCaption(g.b,g.c,g.n)),g.n+' × '+g.k+' 组',denom(g.known.any),denom(g.known.cross),denom(g.novel.cross),denom(g.similar),g.insufficient,`<button class="link" data-reuseblock="${x.id}:${i}">展开</button>`]
 })),pill(x.plan==='lottery'?'独立随机路由':'固定数量 · 打乱顺序','gray'),'一条命中用于初筛。两道不同题出现同类信号计为跨题命中。参考外也可能来自版本和配置变化。C 未用于 A、B 边界计算，另用纯 C 历史组查找相似候选。');
 let strata=x.strata.map((s,i)=>({...s,i})).filter(s=>s.rates&&!s.c).sort((u,v)=>u.b/u.n-v.b/v.n);
 if(strata.length)out+=box('低比例混入 · 同题对照',table(['B 请求占比','B 实际请求','概率信号','校正 p 值','仅看回答的偏移','校正 p 值','查看'],strata.map(g=>[pct(g.b/g.n),g.b*g.k+' / '+g.n*g.k,...rateCells(g.rates.prob),...rateCells(g.rates.text),`<button class="link" data-reuseblock="${x.id}:${g.i}">明细</button>`])),
    pill('按原比例汇总','gray'),'使用独立的初始 A、B 参考，按题与纯 A 组比较。概率信号指接近 B 的回答。纯文本偏移指 A 参考未见、且 B 参考至少一半选择的回答，其他模型也可能触发。按题计算条件精确概率，按对比组数做 Bonferroni 校正，重复题相关性可能影响结果。'+baselineNote(strata[0].rates));
 return out
}
function pLabel(v){return v==null?'证据不足':v<.0001?'＜0.0001':dec(v,4)}
function rateCells(v){return [v.hits+' / '+v.n,pill(pLabel(v.adjusted),v.supported?'warn':'gray')]}
function baselineNote(a){return ' 纯 A 对照中，概率信号 '+a.prob.baseline+' / '+a.prob.control+'，文本偏移 '+a.text.baseline+' / '+a.text.control+'。'}
const phase={none:'未见信号',single:'单题线索',cross:'跨题命中',insufficient:'证据不足'};
const explain={outside:'参考外',A:'接近 A',B:'接近 B',ambiguous:'无法区分',insufficient:'证据不足'};
function singleReview(x){
 const b=x.blocks[0],u=b.rates;
 let out=box('单路抽检',table(['可判','B 信号','参考外','库内候选','文本分布','详情'],[[b.usable+' / '+b.n,phase[b.candidate],phase[b.novel],esc(b.similar),explain[b.text.verdict],`<button class="link" data-reuseblock="${x.id}:0">逐条查看</button>`]]),pill(b.mode==='reply'?'已切换到纯文本':'使用候选概率','gray'),'可用概率不足时自动降为组级文本对照。未向检测器提供目标型号。');
 if(u)out+=box('同题偏移',table(['概率信号','校正 p 值','纯文本偏移','校正 p 值'],[[...rateCells(u.prob),...rateCells(u.text)]]),'',baselineNote(u));
 return out
}
function showBlocks(tag){
 const [rid,i]=tag.split(':'),x=vaultData.experiments.find(z=>z.id===rid);
 const r=runs.find(t=>t.meta.id===rid), codes=x.strata?.[i]?.codes;
 const blocks=x.blocks.filter(b=>!codes||codes.includes(b.code));
 const textFlag={rare:'偏移',common:'常见',unseen:'未覆盖',missing:'不可判'};
 show($('#drawer'),dialogHeader('原始分组 · '+blocks.length+' 组')+`<div class="pad"><p class="note">距 A / B 为与最近参考回答的距离。序号可查看原始问答。候选库检索与参考外判断分开进行。</p>${blocks.map((g,j)=>{
   const lines=g.seqs.map((n,k)=>{
     const row=r.rows.find(o=>o.seq===n),p=g.items[k];
     return [view(rid,n),esc(row.case),esc(row.role),markPrediction(p.pred),dec(p.da,2)+' / '+dec(p.db,2),esc(p.similar),textFlag[g.text.events[k]]]
   });
   return `<details ${j?'':'open'}><summary>第 ${j+1} 组　B ${g.b} 条 / ${g.bq} 题　参考外 ${g.u} 条 / ${g.uq} 题</summary><p class="note">${esc(g.code)} · 仅看回答为${explain[g.text.verdict]} · 库内相似候选 ${esc(g.similar)}</p>${table(['序号','题目','角色','判别','距 A / B','库内候选','仅看回答'],lines)}</details>`
 }).join('')}</div>`)
}
function nativeSection(native){
 const detail=native.groups;
 return box('无 logprobs · 纯文本分布对照',table(['批次与角色','请求型号','有效 / 请求','题数','组级判断','参考未覆盖回答','库内候选','查看'],detail.map((g,i)=>[
    link(g.id,'calls',g.id.slice(4,8)+' '+g.id.slice(9,15)+' · '+g.role),esc(g.model),g.usable+' / '+g.n,g.questions,pill(explain[g.verdict],g.verdict==='outside'?'warn':'gray'),g.unseen,esc(g.similar),`<button class="link" data-plainset="${i}">逐题</button>`])),
    link(native.id,'calls','参考批次 →'),'原请求未开启候选概率，按四个选项的真实频次做组级对照。A 为 '+esc(native.models.A)+'，B 为 '+esc(native.models.B)+'。参考组从待测样本中剔除，型号名用于事后核对。单次回答无法可靠识别型号。')
}
function showLetters(i){
 const g=vaultData.native.groups[i],r=runs.find(x=>x.meta.id===g.id);
 const tally=a=>'<code>'+a.join(' / ')+'</code>';
 show($('#drawer'),dialogHeader('纯文本复算 · '+g.model)+`<div class="pad"><p>${pill(explain[g.verdict])}　累计对数似然差 ${dec(g.score,2)}　明显未覆盖 ${g.unusual} 题</p>
 <p class="note">各列按 A、B、C、D 的顺序统计。同题参考频数加 0.5 平滑，每题贡献限制在 ±4，正值倾向参考 B。两题以上各有至少两条且至少一半回答未被覆盖时，先判为参考外。</p>
 ${table(['题目','参考 A','参考 B','待测回答','偏移','未覆盖'],g.details.map(v=>[esc(v.key),tally(v.a),tally(v.b),tally(v.target),dec(v.score,2),v.unseen]))}
 <h3>原始响应</h3>${table(['序号','题号','回答','与参考比较'],g.seqs.map((n,k)=>{const row=r.rows.find(t=>t.seq===n);return [view(g.id,n),esc(row.case),esc(row.score.choice),({unseen:'未覆盖',rare:'偏移',common:'常见',missing:'不可判'})[g.events[k]]]}))}</div>`)
}
function samplingCoverage(v){
 const ns=set(v.coverage.map(e=>e.n));
 return box('独立随机路由 · 抽样覆盖',table(['假定混入概率',...ns.map(n=>n+' 次抽样'),'至少抽到一次达 95%'],set(v.coverage.map(e=>e.prob)).map(p=>{
    const row=v.coverage.filter(e=>e.prob===p);
    return [pct(p),...row.map(g=>pct(g.one)+' / '+pct(g.cross)),row[0].n95+' 次']
  })),`<button data-vault="collect" ${data.job?.active||runs.some(r=>!r.verified)?'disabled':''}>新增实测 · 先算预算</button>`,'每格依次为至少抽到一次、至少两道不同题抽到的概率。按独立分流、五道题等量抽样解析计算。这是抽样概率，实际识别还取决于模型差异与响应质量。')
}
async function showMatches(val){
 const [uid,n]=val.split(':'),rows=await api('/api/matches?id='+uid+'&seq='+n);
 show($('#drawer'),dialogHeader('同参问答 · '+rows.length+' 条')+`<div class="pad"><p class="note">仅列出调用地址、请求型号、全部参数与题面相同的原始记录。每个序号都可直接打开，无需再次付费。</p>${table(['时间','试验','回答状态','原始问答'],rows.map(x=>[when(x.started),esc(name(runs.find(r=>r.meta.id===x.id))),x.ok?esc(x.finish):pill('请求失败','warn'),view(x.id,x.seq)]))}</div>`)
}
async function collectDialog(){
 let modal=$('#modal');
 show(modal,dialogHeader('新增实测 · 预算预检')+`<div class="pad"><label>检测方式<select id="liveKind"><option value="plain">纯文本抽检 · 不发送 logprobs</option><option value="watch">概率抽检 · 缺失时尝试文本判别</option><option value="lottery">独立随机路由 · 每次请求单独分配 A 或 B</option></select></label>
 <label id="livePick">待测型号<select id="livePreset">${['tier','default','reverse'].map(k=>opt(k,data.profiles[k].T,'tier')).join('')}</select></label>
 <label id="liveProportion" hidden>B 路由概率<select id="liveRate">${[.005,.01,.02,.05,.1].map(p=>opt(p,pct(p),.01)).join('')}</select></label>
 <label>请求数<select id="liveN">${[20,72,100,300,500].map(n=>opt(n,n,72)).join('')}</select></label>
 <p class="note" id="liveHint"></p><div class="lineItem"><span>本轮预留上限</span><b id="livePrice"></b></div>
 <p class="note">预检与读取参考不发模型请求。确认后会使用 AGICTO 余额进行真实调用，按本地单价和最大输出预留。此前问答不会重复计为新样本。</p><div class="actions"><button data-close>取消</button><button id="buyLive" class="primary" disabled>确认付费采样</button></div><p id="liveError" class="red"></p></div>`);
 let ticket=0,plan;
 async function update(){
   const token=++ticket;
   $('#buyLive').disabled=true;$('#livePrice').textContent='计算中…';$('#liveError').textContent='';
   const k=$('#liveKind').value;
   $('#livePick').hidden=k==='lottery';$('#liveProportion').hidden=k!=='lottery';
   $('#liveN').options[0].disabled=k==='plain';
   if(k==='plain'&&Number($('#liveN').value)<72)$('#liveN').value='72';
   const params={plan:k,n:Number($('#liveN').value),rate:Number($('#liveRate').value),preset:$('#livePreset').value};
   try{
     const price=await api('/api/planlive',params);
     if(token!==ticket||!modal.open)return;
     plan={...params,confirmed:true,budget:price.upper,anchors:price.anchors};
     $('#livePrice').textContent='¥ '+dec(price.upper,6);
     $('#liveHint').textContent=price.questions+' 道题 · '+Object.values(price.models).join(' / ')+(k==='lottery'?'。每次独立抽取，本轮可能一次 B 都没有。':'');
     $('#buyLive').disabled=false
   }catch(e){if(token===ticket&&modal.open){$('#liveError').textContent=e.message;$('#livePrice').textContent='预检失败'}}
 }
 for(const s of modal.querySelectorAll('select'))s.onchange=update;
 $('#buyLive').onclick=async()=>{
    $('#buyLive').disabled=true;
    try{await api('/api/start',plan);modal.close();location.hash='#home';await refresh(true)}
    catch(e){if(modal.open){$('#liveError').textContent=e.message;$('#buyLive').disabled=false}}
 };
 await update()
}

