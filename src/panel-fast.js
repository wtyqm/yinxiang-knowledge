
'use strict'
const $=s=>document.querySelector(s)
const esc=v=>String(v??'').replace(/[&<>"']/g,c=>'&#'+c.charCodeAt(0)+';')
const key=location.hash.slice(1)||sessionStorage.yx
if(location.hash){history.replaceState(null,'','/');sessionStorage.yx=key}
const names=['运行总览','会话追踪','知识目录','更新任务','检索诊断']
let tab=0,a,query='',selected,revision=0,detailRevision=0,scope='',turns,bySession
const time=x=>x?new Date(x*1000).toLocaleString('zh-CN',{month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false}):'暂无时间'
const pct=(n,d)=>d?Math.round(n/d*100)+'%':'—'
const count=(list,k,v)=>list.filter(x=>x[k]===v).length
const group=(rows,fn)=>{
 const result=new Map()
 for(const r of rows){const k=fn(r);if(!result.has(k))result.set(k,[]);result.get(k).push(r)}
 return [...result]
}
const safeText=t=>String(t||'').replace(/(?:Other\/|cloud\/|map-|补充\/)[\w./-]+|(?:[a-f0-9]{8}-[a-f0-9-]{27,}|[a-f0-9]{12,})|(?:[a-z]:\\|https?:\/\/)\S+|[\w.-]+@[\w.-]+|\b\w+=\S+/gi,'…').trim()
const prose=(t,fallback='')=>{
 const s=safeText(t)
 return s&&s!=='已隐藏'&&/[\u3400-\u9fff]/.test(s)&&!/Traceback|Error:|^Exception|^\s*[\[{]/.test(s)?s:fallback
}
const project=p=>a.projectNames?.[p]||(!p?'未指定项目':p.startsWith('Other/')?'其他项目':p==='Unknown'?'未识别项目':safeText(p))
const card=(title,body,hint='')=>`<article><h2>${title}</h2>${hint?'<p class="hint">'+esc(hint)+'</p>':''}${body}</article>`
const small=s=>s?`<small class="sub">${esc(s)}</small>`:''
const line=(k,v)=>`<div class="line"><span>${esc(k)}</span><b>${esc(v)}</b></div>`
const empty=s=>`<div class="empty">${esc(s)}</div>`
const tag=(label,tone='')=>`<span class="tag ${tone}">${esc(label)}</span>`
const table=(heads,rows,msg='所选范围内暂无记录')=>rows.length?
 `<div class="scroll"><table><thead><tr>${heads.split(' ').map(x=>'<th>'+x+'</th>').join('')}</tr></thead>
 <tbody>${rows.map(row=>'<tr>'+row.map((x,i)=>'<td data-label="'+heads.split(' ')[i]+'"><div>'+x+'</div></td>').join('')+'</tr>').join('')}</tbody></table></div>`:empty(msg)
const identity=x=>JSON.stringify([x.p,x.s,x.t])
const sessionId=x=>JSON.stringify([x.p,x.s])
const userFields={lookupDetails:'检索依据\n',words:'检索词',matched:'匹配数',loaded:'返回数',p:'项目',s:'会话编号',t:'轮次编号',id:'编号',item:'对象',stage:'步骤',status:'检索状态',result:'结果',detail:'记录',batch:'批次',state:'状态',reason:'原因',due:'内部时间（不代表下次执行时间）',tries:'尝试次数',ms:'耗时（毫秒）',flag:'标记',old:'原值',new:'新值',kind:'变更类型',v:'版本',rating:'评价',level:'层级',version:'版本',error:'错误',code:'退出码',metric:'指标',k:'索引标识'}
function tech(x,id,fields=Object.keys(userFields)){
 if(['turn','detail'].includes(id[0])){
  if(x.lookupDetails)fields=['lookupDetails',...fields.filter(k=>k!=='words')]
  else if(x.words&&x.words!=='已隐藏')x={...x,words:x.words+'（仅保留展示词，完整条件未记录）'}
 }
 const entries=fields.filter(k=>x[k]!==undefined&&x[k]!==null&&x[k]!=='')
 if(!entries.length)return ''
 const text=entries.map(k=>userFields[k]+'　'+(k==='due'&&x[k]?time(x[k])+' · ':'')+x[k]).join('\n')
 return `<details class="tech" data-id="${esc(JSON.stringify([tab,id]))}"><summary>技术详情</summary><div class="raw">${esc(text)}</div></details>`
}
const stageNames={index:'更新索引',drafts:'收集草稿',pull:'读取云端更新',worker:'知识提炼',push:'同步至印象笔记',sync:'知识同步',reconcile:'核对变更',finish:'记录检索结果',hook:'接收提问',maintain:'整理历史记录',phase:'记录后台进度',drain:'处理待入库记录',begin:'开始后台处理',map:'知识地图',topics:'知识主题'}
const stages='草稿收集 提炼 草稿 备份 索引 模型 隔离 证据 入口 回答 主题 云端 自动检索 简报 筛选 主动查阅 知识 同步 地图'.split(' ')
const stage=k=>Object.hasOwn(stageNames,k)?stageNames[k]:(stages.includes(k)?k:'后台处理')
const results={ok:'已完成',idle:'暂无待处理任务',ready:'等待处理',running:'正在处理',done:'已完成',disabled:'已关闭',budget:'额度受限或处于暂停期',skipped:'已跳过',filtered:'已过滤',obsolete:'来源已更新或失效',candidate:'候选',active:'已生效',accepted:'已采纳',pending:'等待复核',rejected:'未采纳',deleted:'已移除',conflict:'同步冲突',remote_review:'云端修改待复核',cooldown:'等待恢复',None:'未记录结果',retry:'等待重试',failed:'处理失败',draft:'已生成草稿',invalid:'未通过校验',timeout:'处理超时',unknown:'状态未知'}
const stageResult=s=>Object.hasOwn(results,s)?results[s]:(/^[\u3400-\u9fff\d 、，。项·（）]+$/.test(s||'')?s:'暂时无法确认处理结果')
const reasons={no_result:'没有收到提炼结果',missing:'返回的结果缺少这一项',invalid:'提炼结果未通过校验',limited:'模型调用受到限制',cli_error:'未能完成模型调用',tool_violation:'提炼过程使用了不允许的工具',TimeoutExpired:'模型调用超时'}
function explanation(x){
 const raw=String(x.state||x.result||''), code=x.reason||String(x.detail||'').split(' · ')[0]
 const label=stageResult(raw)
 if(['retry','等待重试','failed'].includes(raw)||(raw==='失败'&&x.stage==='提炼')){
  const pending=raw==='retry'||raw==='等待重试'
  const next=pending?'系统正等待自动重试'+(x.due>a.now?'，最早可在 '+time(x.due)+' 再次处理':'')+'，暂时无需操作。':'系统已停止自动重试，请展开技术详情查看处理记录。'
  return [pending?'等待重试':'提炼失败',(reasons[code]||'暂时无法确定失败原因')+'，本次提炼未完成。'+next,'amber']
 }
 if(/失败|错误|异常|冲突|耗尽|超时|拒绝|conflict|timeout/.test(raw)){
  const conflict=/冲突|conflict/.test(raw)
  const why=conflict?'本地与云端的记录存在冲突，暂时无法确认同步结果。请核对两端版本。':
   raw==='重试耗尽'?'备份未完成，已停止自动重试。请核对原记录和技术详情。':
   raw.includes('invalid')?'内容未通过校验，本项未收录。请核对草稿和对应原文。':
   stage(x.stage)+'未正常完成，结果暂时无法确认。请查看技术详情。'
  return [conflict?'同步冲突':raw.startsWith('失败')?'处理失败':label,why,'amber']
 }
 if(x.stage==='自动检索'){
  const [title,msg,tone]=retrieval({status:raw})
  if(!normal({status:raw}))return [title,msg,tone]
 }
 if(raw==='按规则不适用')return ['无需提炼','这类记录按当前规则不进入提炼队列。','muted']
 if(raw==='未发现'&&x.stage==='草稿收集')return ['本轮没有草稿','','muted']
 if(x.stage==='证据'&&raw==='accepted')return ['已采纳这项决定，可回查原始选择','','']
 if(raw==='budget'||raw==='额度或冷却中')return ['暂缓提炼','额度受限或任务处于暂停期，暂时无法确定恢复时间。请稍后查看。','amber']
 if(raw==='ready'||raw==='排队')return ['等待处理','','muted']
 if(raw==='running'||raw==='处理中')return ['正在提炼','','']
 if(raw==='等待来源')return ['等待来源','尚未取得对应的原始记录，请稍后查看。','muted']
 if(raw==='结束记录缺失')return [label,'没有收到本轮结束信息，暂时无法确认最终结果。请核对原对话。','amber']
 if(label==='暂时无法确认处理结果'||raw==='None')return [label,'缺少可识别的处理信息，请查看技术详情。','muted']
 return [label,'',/等待|跳过|暂无|关闭|未|候选|冷却|过滤|待审/.test(label)?'muted':'']
}
function status(x){
 const [name,msg,tone]=explanation(x)
 return tag(name,tone)+(msg?`<div class="message">${esc(msg)}</div>`:'')
}
const normal=x=>['已返回','无匹配','命中未加载','同会话已返回','章节暂停或待核实'].includes(x.status)
function retrieval(x){
 const n=x.matched||0,m=x.loaded||0
 if(x.status==='已返回')return ['已返回',`找到 ${n} 条，返回 ${m} 条`,'']
 if(x.status==='无匹配')return ['未找到相关知识','','muted']
 if(x.status==='候选待选')return ['候选待选','等待选择主题，未加载正文。','muted']
 if(x.status==='同会话已返回')return ['已去重','同一会话已返回相同内容。','muted']
 if(x.status==='章节暂停或待核实')return ['暂停引用','请核对章节依据或复核进度。','amber']
 if(x.status==='命中未加载')return ['未返回',`找到 ${n} 条，本轮未加载。`,'muted']
 if(x.status==='超时'||x.status==='检索异常')return [x.status==='超时'?'检索超时':'检索异常','无法确认是否有相关知识。请查看本轮事件记录。','amber']
 if(x.status?.startsWith('未检索'))return ['本轮未检索',prose(x.status.split('·')[1]),'muted']
 return ['结果待确认','暂时无法确认检索结果，请查看本轮事件记录。','muted']
}
function summary(x){
 const [name,msg,tone]=retrieval(x)
 return tag(name,tone)+small(msg)+(x.usageText?small(esc(x.usageText)):'')
}
function turnText(r){
 return r.question||'提问待索引'
}
function turnLink(ref,dated=false){
 const id=identity(ref),r=turns.get(id)
 if(!r)return small('当前范围内无法查看来源')
 return `<button class="link" data-turn="${esc(id)}">${dated&&r.question?esc(time(r.at))+" · ":""}${esc(turnText(r))}</button>`
}
const sessionTitle=r=>r.session||bySession.get(sessionId(r))||'未命名会话'
const trace=rows=>table('时间 所属项目 提问 检索结果 记录',rows.map(x=>[
 time(x.at),esc(project(x.p)),turnLink(x),summary(x),tech(x,['turn',identity(x)])
]),'所选范围内还没有对话记录。')
function conversations(){
 const rs=a.turns
 return group(rs,sessionId).map(([id,list],i)=>{
  const x=list[0]
  return `<details class="session" ${i?'':'open'} data-id="${esc(id)}"><summary>${esc(sessionTitle(x))} <span>${esc(project(x.p))} · ${time(x.at)} · ${list.length} 轮</span></summary>${trace(list)}</details>`
 }).join('')||empty(query?'没有找到符合条件的对话。请调整关键词或筛选范围。':'所选范围内暂无对话记录。')
}
// Only the global task list folds successful, fully understood cache checks.
function checkSummary(x){
 if(x.result!=='完成'||!['index','pull'].includes(x.stage)||typeof x.detail!=='string')return null
 const fields=Object.create(null)
 for(const pair of x.detail.trim().split(/\s+/)){
  const match=/^([a-z_]+)=(\d+)$/.exec(pair)
  if(!match||match[1] in fields||!Number.isSafeInteger(+match[2]))return null
  fields[match[1]]=+match[2]
 }
 const index=x.stage==='index'
 const totals=index?['bound','cached','remote_only','unbound_files']:['manual_cached','archive_cached','excluded']
 const changes=index?{indexed:'已索引',removed:'已移除索引'}:{manual:'更新笔记',archive:'更新归档',removed:'已移除索引'}
 const warnings=index?{missing:'缺少本地文件',unmatched:'未匹配',damaged:'文件损坏'}:{unreadable:'缺少云端正文'}
 const labels={...changes,...warnings}
 if(!Object.keys(fields).every(k=>totals.includes(k)||Object.hasOwn(labels,k)))return null
 const active=Object.keys(labels).filter(k=>fields[k]>0)
 if(active.length)return tag(active.map(k=>labels[k]+' '+fields[k]+' 篇').join(' · '),active.some(k=>Object.hasOwn(warnings,k))?'amber':'')
 const complete=index?fields.bound===(fields.cached||0)+(fields.remote_only||0):totals.some(k=>k in fields)
 return complete?'':null
}
function backgroundEvents(rows){
 const visible=[],quiet=[]
 for(const row of rows)(checkSummary(row)===''?quiet:visible).push(row)
 const renderRow=x=>checkSummary(x)||status(x)
 if(!quiet.length)return events(rows,renderRow)
 const counts=['index','pull'].map(k=>[stage(k),count(quiet,'stage',k)])
  .filter(([,n])=>n).map(([label,n])=>label+' '+n+' 条').join(' · ')
 const main=visible.length?events(visible,renderRow):small('最近的检查均无变化。')
 return main+'<details class="session" data-id="quiet-background-checks"><summary>无变化的检查（'+quiet.length+' 条）<span>'+esc(counts)+'</span></summary>'+events(quiet)+'</details>'
}
function events(rows,describe=status){
 return table('时间 处理步骤 结果与说明 记录',rows.map(x=>[
  time(x.at),esc(stage(x.stage)),describe(x),tech(x,['event',x.seq??x.k,x.batch,x.stage,x.at])
 ]))
}

function plot(data=a){
 let arr=[],max=1
 for(let i=+$('#days').value-1;i>=0;i--){
 let day=new Date(data.now*1000);day.setHours(0,0,0,0);day.setDate(day.getDate()-i)
 const key=[day.getFullYear(),String(day.getMonth()+1).padStart(2,'0'),String(day.getDate()).padStart(2,'0')].join('-')
 const [total,h]=data.stats.daily[key]||[0,0]
 max=Math.max(max,total);arr.push([day.getMonth()+1+'/'+day.getDate(),total,h])}
 return '<small>深绿为命中轮次，浅绿为无匹配轮次</small><div class="plot">'+arr.map(([date,n,h],i)=>'<div class="col" title="'+date+' · '+h+' / '+n+'"><small>'+(arr.length<14?n:'')+'</small><div class="stack" style="height:'+Math.max(1,110*n/max)+'px"><div style="height:'+pct(h,n||1)+'"></div></div><small>'+(i%Math.ceil(arr.length/7)?' ':date)+'</small></div>').join('')+'</div>'
}


function rates(data=a){
 const {rounds=0,hits:h=0,rated:n=0,reviews=0,accepted=0,eligible=0,checked=0,read=0,changes=0,pending=0}=data.stats
 const metric=(k,value,msg)=>`<div class="metric">${k}<strong>${value}</strong><small>${msg}</small></div>`
 const rate=(k,num,den,msg)=>metric(k,pct(num,den),den?msg:'暂无可统计数据')
 return '<div class="grid">'+rate('检索命中率',h,rounds,`完成 ${rounds} 轮，${h} 轮有匹配`)+
 rate('评价覆盖率',n,reviews,`共 ${reviews} 项，已评价 ${n} 项`)+
 metric('实际采纳率',eligible?pct(accepted,eligible):'—',`采纳 ${accepted} / ${eligible} 项，不含验收和未评估`)+
 metric('验收核对',checked+' 项','主动展开正文 '+read+' 篇')+'</div>'
}
function overview(){
 const h=a.heartbeat,stale=h.next&&a.now>h.next+600
 const last=h.phase==='stopped'?'已停止':stale?'未按计划更新':h.completed?time(h.completed)+(h.code?' 运行异常':' 已完成'):h.started?time(h.started)+' 已开始':'暂无运行记录'
 return card('项目知识',line('已发布','L1 · '+(a.knowledge?.docs[1]||0)+' 篇　 L2 · '+(a.knowledge?.docs[2]||0)+' 篇　 L3 已暂停')+line('下次文档维护',a.knowledge?.due?time(a.knowledge.due):'暂停')+'<button data-tab="2">浏览知识目录 →</button>')+rates()+'<div class="pair">'+card('检索趋势',plot())+
 card('后台运行 · 全局',line('最近一次运行',last)+line('下次后台检查',h.next?time(h.next):'尚未安排')+
 line('今日已用提炼次数',a.budget+' / '+a.daily)+line('等待记录的事件',a.backlog+' 条')+tech(h,'heartbeat'))+'</div>'+
 card('最近对话',trace(a.turns.slice(0,8)))+card('最近的后台任务 · 全局',backgroundEvents(a.phases),'按时间倒序显示最近的处理步骤，不受项目和日期筛选影响。')
}
let queueFilter=''
function queue(){
 const options=[['','全部任务'],['daily','日常任务'],['history','历史任务'],['ready','等待处理'],['running','正在提炼'],['retry','等待重试'],['failed','提炼失败']]
 const controls=`<div class="pager"><select id="jobFilter" aria-label="筛选提炼状态">${options.map(([key,label])=>'<option value="'+key+'" '+(queueFilter===key?'selected':'')+'>'+label+'（'+(a.capture.jobCounts[key||'total']||0)+'）</option>').join('')}</select>
 </div>`+pager('jobs')
 const jobs=table('来源 项目 处理进度 已尝试 记录',a.jobs.map(j=>[
  turns.has(identity(j))?turnLink(j):esc(j.title||'历史提炼任务')+small('当前范围内无法查看来源'),
  esc(project(j.p))+small(j.lane==='daily'?'日常':'历史'),status(j),j.tries+' 次',tech(j,['job',j.p,j.id])
 ] ),queueFilter?'没有符合该状态的任务。':'当前没有排队、处理中或失败的提炼任务。')
 const history=table('时间 来源 处理步骤 结果与说明 记录',a.events.map(x=>[
  time(x.at),turnLink(x)+small(project(x.p)),esc(stage(x.stage)),status(x),tech(x,['history',x.seq])
 ]))
 return card('当前提炼队列',controls+jobs,'按项目显示，包含所选日期之前的任务。')+
 card('草稿与处理记录',pager('events')+history,'收集草稿后还需提炼和审核。是否形成正式知识，请查看“知识更新”。')
}
const changeWords={active:'已生效',candidate:'候选',pending:'待复核',accepted:'已采纳',rejected:'未采纳',remote_review:'云端修改待复核',conflict:'同步冲突',archived:'已归档',deleted:'已移除'}
function readableVersion(v){
 const m=/^v?(\d{1,8})(?: r\d+)?(?: (.+))?$/.exec(v||'')
 if(!m)return changeWords[v]||''
 const text=changeWords[m[2]]||prose(m[2])
 return '第 '+m[1]+' 版'+(text?'（'+text+'）':'')
}
function refLinks(x){
 let refs
 try{refs=JSON.parse(x.refs)}catch{}
 if(!Array.isArray(refs)||!refs.length)return small('未记录来源对话')
 return refs.filter(Array.isArray).map(([s,t])=>turnLink({s,t,p:x.p},true)).join('<br>')||small('来源信息不完整')
}
function changeRow(x){
 const map=x.item?.startsWith('map-'),sync=x.item?.startsWith('cloud/'),extra=x.item?.startsWith('补充/')
 const label=map?'知识地图':extra?'主题补充':sync?'云端同步':'知识主题'
 const name=x.title||label+(map?'':' · 当时的标题不可用')
 const before=readableVersion(x.old),after=readableVersion(x.new)
 const conflict=/冲突|conflict|remote_review/.test([x.kind,x.new].join(' '))
 const type=x.kind==='写入并回读'?'云端已写入并核对':x.kind==='补充accepted'?'补充已采纳':x.kind==='补充rejected'?'补充未采纳':x.kind
 return [time(x.at),esc(name)+small(project(x.p)+(x.title?' · '+label:'')),status({stage:'同步',result:conflict?'同步冲突':type})+
 small([before,after].filter(Boolean).join(' → ')),refLinks(x),tech(x,['change',x.id])]
}
function updates(){
 const maps=a.maps.map(m=>{
  const group=m.id.slice(4),label=['ProjectW','IClient','Codex'].includes(group)?group:'其他项目'
  return `<div class="line"><b>${esc(label)} · 知识地图</b><span>第 ${Number(m.version)} 版　${m.flag?status({stage:'地图',result:m.flag}):tag('无冲突标记')}</span>${tech(m,['map',m.id])}</div>`
 }).join('')
 return card('知识与同步变更',pager('changes')+table('时间 知识或对象 变化 来源对话 记录',a.changes.map(changeRow)),'只展示已记录的版本与状态变化，云端同步不会计作新增主题。')+
 card('知识地图 · 全局',maps||empty('暂无地图版本记录。'))
}
const versionText=x=>/^\d{1,8}$/.test(x.v)?'第 '+x.v+' 版':'历史版本'
function itemName(x){
 return x.title||(({'导航':'知识导航','来源':'来源笔记','正文':'知识正文','摘要':'知识摘要'}[x.level]||'知识条目')+' · 当时的标题不可用')
}
function quality(){
 const issues=a.suggestions.map((x,i)=>{
  const title=x.item?itemName({...x,title:x.subject})+' · '+versionText(x):'检索记录'
  const links=x.samples.map(t=>turnLink(typeof t==='object'?t:a.turns.find(r=>r.t===t)||{},true)).join(' ')
  return `<div class="issue"><h3>${esc(x.title)} · ${esc(title)}</h3>${small(project(x.p)+' · '+x.samples.length+' 个样本')}<p>${esc(prose(x.why,'请核对以下对话与知识内容。'))}</p>${links}${tech(x,['advice',x.p,x.item,x.v,x.title,x.why],['item','v'])}</div>`
 }).join('')
 const byVersion=group(a.reviews,x=>JSON.stringify([x.p,x.id,x.v]))
 const rows=byVersion.map(([id,rs])=>{
  const x=rs[0],rated=rs.length-count(rs,'rating','未评估')
  return [esc(itemName(x))+small(project(x.p)+' · '+versionText(x)+(x.title?'':' · '+time(x.at))),rs.length,
   rated?pct(rated,rs.length):'尚未评价',...['已采纳','验收核对','辅助参考','无帮助','过时或错误'].map(k=>count(rs,'rating',k)),tech(x,['version',id],['p','id','v'])]
 })
 const historic=Object.entries(a.historic).map(([metric,n])=>{
  const [k,...rest]=metric.split(' ')
  const labels={'轮次':'累计对话轮次','已返回':'已返回知识的轮次','返回':'纳入评价的知识项','无匹配':'未找到相关知识的轮次','命中未加载':'找到但未加载的轮次','已采纳':'被采纳的知识项','未评估':'尚未评价的知识项'}
  const name=Object.hasOwn(labels,metric)?labels[metric]:(Object.hasOwn(stageNames,k)||stages.includes(k)?stage(k)+' · '+stageResult(rest.join(' ')):stageResult(metric))
  return `<div class="line"><span>${esc(name)}</span><b>${n} 次</b>${tech({metric},['hist',metric])}</div>`
 }).join('')
 return rates()+card('使用反馈与建议',!a.analysis?empty('分析已关闭，目前不生成建议。'):issues||empty(!a.reviews.length&&!a.turns.length?'当前范围没有可分析的样本。':'已有样本，暂未达到建议条件。'),'建议只供核对，不会自动修改知识。')+
 card('各版本的使用情况',table('知识与版本 样本 评价覆盖率 已采纳 验收核对 辅助参考 无帮助 过时或错误 记录',rows),'采纳率排除验收核对和未评估。辅助参考单独统计，未评估不计作无帮助。')+
 card('长期统计',historic||empty('尚未采集到历史数据。'),'包含已清理的历史明细汇总，不受所选日期限制。')
}
function warnings(){
 const h=a.heartbeat,f=a.fault
 const prior=$('#warn details[open]')?.dataset.id
 let messages=[]
 if(f.at)messages.push(time(f.at)+' · '+esc(stage(f.stage))+'曾出现异常，相关记录可能不完整。请核对对应时间的处理记录。'+tech(f,['fault',f.at]))
 if(h.next&&a.now>h.next+600)messages.push('后台已超过计划时间 10 分钟未更新，提炼和同步可能延迟。请检查后台是否在运行。')
 if(h.code)messages.push('最近一次后台运行未正常结束，请检查运行总览中的后台任务。')
 if(a.phases.some(x=>/失败|failed/.test(x.result)))messages.push('近期后台任务有失败记录，部分步骤可能未完成。<button class="link" data-batches>查看后台任务</button>')
 $('#warn').innerHTML=messages.map(m=>'<div>'+m+'</div>').join('')
 if(prior&&$('#warn details')?.dataset.id===prior)$('#warn details').open=true
}


function render(keep=true){
 if(!a||tab>=2)return
 const view=$('#view')
 const activeJob=document.activeElement.id==='jobFilter'
 const open=new Map([...view.querySelectorAll('details')].map(el=>[el.dataset.id,el.open]))
 const scroll=[...view.querySelectorAll('.scroll')].map(x=>[x.scrollTop,x.scrollLeft])
 const focus=document.activeElement.closest('summary')?.parentElement?.dataset.id
 const top=window.scrollY
 const pages=[overview,()=>card('按会话浏览','<input id="find" type="search" aria-label="搜索对话" placeholder="搜索标题、提问、检索词或状态" value="'+esc(query)+'"><div id="list">'+pager('turns')+conversations()+'</div>'),queue,updates,quality]
 view.innerHTML=pages[tab]()
 if(keep){
  view.querySelectorAll('details').forEach(el=>{
   if(open.has(el.dataset.id))el.open=open.get(el.dataset.id)
   if(focus===el.dataset.id)el.querySelector('summary').focus({preventScroll:true})
  })
  view.querySelectorAll('.scroll').forEach((el,i)=>{if(scroll[i])el.scrollTo(scroll[i][1],scroll[i][0])})
  if(activeJob)$('#jobFilter')?.focus({preventScroll:true})
  window.scrollTo(0,top)
 }
}
async function api(path,params,signal){
 const r=await fetch('/api/'+path+'?'+new URLSearchParams(params),{signal,headers:{Authorization:'Bearer '+key}})
 if(!r.ok)throw Error('请求失败')
 return r.json()
}
function indexData(){
 turns=new Map(a.turns.map(x=>[identity(x),x]))
 bySession=new Map()
 for(const x of a.turns)if(x.title&&!bySession.has(sessionId(x)))bySession.set(sessionId(x),x.title)
}
function connection(msg){$('#connection').textContent=msg}
let offsets={},active=null,rendered='',timer,loadingKey=''
function pager(k){
 const {index,total,size}=a.pages[k],n=Math.ceil(total/size)
 return n<2?'':'<div class="pager"><button data-list="'+k+'" data-at="'+(index-1)+'" '+(index?'':'disabled')+'>上一页</button><span>第 '+(index+1)+' / '+n+' 页 · '+total+' 条</span><button data-list="'+k+'" data-at="'+(index+1)+'" '+(index+1<n?'':'disabled')+'>下一页</button></div>'
}
function params(){
 return {p:$('#project').value,request:JSON.stringify({tab,days:+$('#days').value,pages:offsets,mode:tab===2?queueFilter:tab===4?filterMode:'',q:tab===1?query:tab===4?checkQuery:''})}
}
function refresh(auto=false){
 if(tab>=2)return gload(auto)
 const arg=params(),next=JSON.stringify(arg),keep=rendered===next
 if(active && loadingKey===next && (auto||!active.auto))return active.promise
 if(auto&&active)return active.promise
 if(active)active.controller.abort()
 const id=++revision,controller=new AbortController()
 loadingKey=next
 if(auto&&keep&&a)arg.since=a.revision
 // On a slow first read, show independent diagnostic totals without inventing review counts.
 const preview=!keep&&tab===0?setTimeout(async()=>{
  try{
   const data=await api('summary',{p:arg.p,days:$('#days').value},controller.signal)
   if(id!==revision||!active||tab!==0)return
   $('#view').innerHTML=rates(data)+card('检索趋势',plot(data))+card('正在核对知识状态',small('复核统计、队列和最近对话仍在加载，请稍候。'))
   $('#sync').textContent='已读取检索统计 · 正在加载其他记录'
  }catch{/* The primary request has its own error handling. */}
 },250):null
 const promise=(async()=>{
 try{
  const data=await api('view',arg,controller.signal)
  if(id!==revision)return
  if(data.legacy){location.replace('/?legacy=1');return}
  if(data.unchanged){connection('');$('#sync').textContent=(a.collect?'正在收集记录':'已暂停采集')+'  ·  '+time(data.now)+' 已检查';return}
  if(auto&&($('dialog').open||['find','vquery'].includes(document.activeElement.id)))return
  const changed=a&&data.revision!==a.revision&&keep&&Object.values(offsets).some(x=>x>0)
  const input=document.activeElement,focus=['find','vquery'].includes(input.id)?[input.id,input.selectionStart,input.selectionEnd]:null
  const same=scope===tab && a?.selectedProject===arg.p
  data.selectedProject=arg.p
  a=data;scope=tab;indexData()
  $('#project').innerHTML='<option value="">全部项目</option>'+a.projects.map(v=>'<option value="'+esc(v)+'">'+esc(project(v))+'</option>').join('')
  $('#project').value=arg.p
  $('#sync').textContent=(a.collect?'正在收集记录':'已暂停采集')+'  ·  '+time(a.now)+' 更新'
  connection(changed?'数据已更新，翻页位置可能变化。':'')
  warnings();render(same);rendered=next
  if(focus){const el=$('#'+focus[0]);if(el){el.focus({preventScroll:true});el.setSelectionRange(focus[1],focus[2])}}
 }catch(e){
  if(id!==revision||e.name==='AbortError')return
  $('#sync').textContent='连接中断 · 数据未刷新'
  connection('暂时无法更新记录。请点击刷新，或使用旧版面板。')
  if(!keep){rendered='';a=null;$('#view').replaceChildren();$('#warn').replaceChildren()}
 }finally{clearTimeout(preview);if(id===revision)active=null}
 })()
 active={promise,controller,auto}
 return promise
}
async function expand(el){
 if(!el.open||el.dataset.loading||el.dataset.loaded)return
 const entry=a.capture.items.find(x=>x.id===el.dataset.key)
 if(!entry)return
 const body=el.querySelector('.proof')
 el.dataset.loading='1'
 try{
   const req={tab:4,days:+$('#days').value,pages:{},q:'',mode:'',project:entry.p,id:entry.id,v:entry.v}
   const r=await api('view',{p:a.selectedProject,request:JSON.stringify(req)})
   if(!el.isConnected)return
   if(r.expired||r.v!==entry.v){body.textContent='依据已变化，请刷新。';return}
   body.innerHTML=reviewBody(r);el.dataset.loaded='1'
 }catch{body.textContent='暂时无法查看，重新展开以重试。'}
 finally{delete el.dataset.loading}
}
document.addEventListener('toggle',e=>{if(e.target.matches('details.decision[open]'))expand(e.target)},true)
function changeScope(){
 offsets={};queueFilter='';detailRevision++
 return refresh()
}
function typeSearch(e){
 if(!['find','vquery'].includes(e.target.id))return
 if(e.target.id==='find')query=e.target.value
 else checkQuery=e.target.value
 offsets={};clearTimeout(timer)
 if(active){revision++;active.controller.abort();active=null}
 if(!e.isComposing)timer=setTimeout(()=>refresh(),220)
}


async function show(id){
 const r=turns.get(id)
 if(!r){connection('当前范围内无法查看来源，请调整日期或项目。');return}
 const rev=++detailRevision
 selected={s:r.s,t:r.t,p:r.p}
 const x=await api('turn',selected)
 if(rev!==detailRevision)return
 if(!x.turn){connection('这条记录已不可用，请刷新列表。');return}
 Object.assign(r,x.turn)
 const list=x.reviews.map(u=>{
  const title=esc(itemName(u))+small((u.sourceProject==='AgentTools'?'Agent 工具流 · ':'')+versionText(u)+' · '+stageResult(u.level))
  return [`<button class="link" data-item="${esc(u.id)}" data-v="${esc(u.v)}">${title}</button>`,
   tag(stageResult(u.rating),u.rating==='已采纳'?'':'muted'),esc(prose(u.reason,u.rating==='未评估'?'尚未评价':'未记录具体用途')),tech(u,['review',u.id,u.v],['id','v','rating','reason'])]
 })
 const evaluated=x.reviews.some(u=>u.rating!=='未评估')
 const note=x.usageText||(evaluated?`采纳 ${count(x.reviews,'rating','已采纳')} 条，辅助参考 ${count(x.reviews,'rating','辅助参考')} 条`:list.length?'尚未评价':'本轮没有知识评价记录')
 const dialog=$('dialog')
 $('#detail').innerHTML=`<h2>${esc(sessionTitle(r))}</h2>${small(project(r.p)+' · '+time(r.at))}
  <button data-intake="choose" data-sid="${esc(r.s)}" data-tid="${esc(r.t)}">指定收录</button><p class="question">${esc(turnText(r))}</p>${summary({...r,usageText:''})}${small(r.words&&r.words!=='已隐藏'?'检索词：'+esc(safeText(r.words)):'')}
 ${tech(r,['detail',id])}<h3>知识使用情况</h3><p class="hint">${note}</p>
 ${table('关联知识 评价 具体用途 记录',list,'没有可展示的知识条目。')}
 <h3>使用时验证</h3>${(x.checks||[]).map(v=>line(v.owner+' · '+v.action,v.detail)).join('')||small('没有记录到新的验证证据。')}<h3>知识提炼</h3>${small(r.capture||'尚无可核对的提炼记录。')}<h3>处理过程</h3>${events(x.events)}
 <div class="actions"><button data-item="">回查当轮问答</button> </div><pre hidden></pre>`
 dialog.showModal()
}
async function raw(b){
 const rev=++detailRevision,pre=$('#detail pre')
 pre.textContent='正在核对原始记录…';pre.hidden=false
 try{
  const r=await api('raw',{...selected,item:b.dataset.item,v:b.dataset.v||''})
  if(rev!==detailRevision)return
  pre.textContent=[r.title,r.content,r.message,r.current?'已有其他版本，未替代当时的内容。':''].filter(Boolean).join('\n')||'暂时无法取得原始记录。'
 }catch{pre.textContent='暂时无法回查，请稍后重试。'}
 pre.scrollIntoView({block:'nearest'})
}
function select(n){
 guideVersion++;if(active){active.controller.abort();active=null;revision++} $('#days').hidden=n>=2;tab=n;detailRevision++;$('h1').textContent=names[n]
 document.querySelectorAll('nav button').forEach((b,i)=>{b.classList.toggle('sel',i===n);b.setAttribute('aria-current',i===n?'page':'false')})
 offsets={};clearTimeout(timer);window.scrollTo(0,0)
 if(scope!==n){$('#view').textContent='正在读取…';rendered=''}
 return refresh()
}
$('nav').innerHTML=names.map((s,i)=>`<button data-tab="${i}"><b aria-hidden="true">${['◫','≡','▤','↻','◇'][i]}</b>${s}</button>`).join('')
document.addEventListener('click',async e=>{
 const b=e.target.closest('button');if(!b)return
 try{
  if(b.dataset.review)return await reviewEntry(b)
  if(b.id==='close')$('dialog').close()
  if(b.id==='refresh')await refresh()
  if('tab' in b.dataset)await select(+b.dataset.tab)
  if(b.dataset.list){offsets[b.dataset.list]=+b.dataset.at;await refresh()}
  if('batches' in b.dataset){await select(0);$('#view > article:last-child')?.scrollIntoView()}
  if(b.dataset.turn)await show(b.dataset.turn)
  if('item' in b.dataset)await raw(b)
 }catch{connection('记录暂时不可用，请稍后刷新。')}
})
$('dialog').onclose=()=>{detailRevision++;$('#detail').replaceChildren();refresh()}
document.addEventListener('change',e=>{if(e.target.id==='jobFilter'){queueFilter=e.target.value;offsets.jobs=0;refresh()}})
document.addEventListener('input',typeSearch)
$('#project').onchange=$('#days').onchange=changeScope
function capturePanel(){
 const c=a.capture
 if(!c?.items)return ''
 if(tab===0||tab===2){
  const counts=[['daily','日常'],['history','历史']].map(([k,label])=>line(label+'待处理',(c.jobCounts[k+'Open']||0)+' 项')).join('')
  return '<div class="pair">'+card('当前提炼进度',counts+line('复核清单',(c.counts['全部']||0)+' 项')+line('失败',(c.jobCounts.failed||0)+' 项'),'按所选项目统计，包含之前的积压任务。')+card('额度与安排 · 全局',line('今日常规剩余',c.remaining+' 次 · '+c.tokens.toLocaleString()+' Token')+line('提炼试跑累计',c.pilot+' / 12 次 · '+c.pt.toLocaleString()+' / 150,000 Token')+small(c.why)+small(c.history?'日常优先，历史保底四分之一。':'历史任务暂停常规调度，仅按已确认的试跑范围处理。'))+'</div>'
 }
 if(tab===3)return card('当前知识状态',pager('latest')+table('主题 所属项目 自动引用 印象笔记',c.latest.map(r=>[esc(prose(r.title)),esc(project(r.p)),esc(r.state),esc(r.cloud)])),'展示各主题的当前版本，不受日期筛选影响。')
 if(tab!==4)return ''
 return ''
}
let filterMode='需要你决策',checkQuery=''
function reviewPanel(){
 const c=a.capture
 if(!c?.meter)return ''
 const xs=c.items,m=c.meter
 const groups=['需要你决策','待自动验证','历史经验','待验证线索','已失效','全部']
 const size=key=>c.counts[key]||0
 const extra=c.followup
 const nextQuota=extra&&(extra.attempts||c.followupState==='open')?line('追加复核 · 独立额度',extra.attempts+' / 4 项')+line('追加用量',extra.tokens.toLocaleString()+' / 40,000 Token')+small(extra.blocked?'追加复核有未结算记录，已暂停。':c.followupState==='open'?'正在复核指定材料。':'追加复核已关闭，不再调用模型。'):''
 const quota=nextQuota+line('复核试跑 · 独立额度',m.attempts+' / 6 次')+line('已计量用量',m.tokens.toLocaleString()+' / 90,000 Token')+small(m.blocked?'有未结算或暂停的批次，已停止新调用。':c.pilotState==='open'?'正在按试跑额度处理。':'独立试跑已关闭，不会自动追加额度。')
 const decisions=size(groups[0])
 if(tab===0)return card('项目知识维护','L3 已暂停。在知识目录管理模块、查看文档，更新任务负责周末提炼。');if(false)return '<div class="pair">'+card('知识核验',line('需要你决策',decisions+' 项')+line('自动查证中',size('queued')+' 项')+line('等待证据',size('waiting')+' 项')+line('暂停引用',size('paused')+' 项')+'<button data-tab="4">查看复核结果</button>',decisions?'请到知识质量与建议查看。':'目前没有需要你决定的事项。')+card('AI 复核 · 全局',quota)+'</div>'
 if(tab===1)return card('本轮知识核验',small('打开提问可查看引用、历史参考、待核验和实际检查结果。命中或采纳本身不会提升等级。'))
 if(tab===2)return card('复核队列 · 与提炼分开计量',quota+pager('reviews')+table('主题 触发原因 状态 上次检查 缺口与后续安排',xs.map(x=>[esc(prose(x.title,'知识条目')),esc(x.kind+'核查'),esc(x.mode),time(x.stamp),esc(x.why+(x.status==='waiting'?' 新证据到达或相关任务命中后再查。':''))])),'条目按项目筛选，额度为全部项目合计。同一版本不会反复复核。')
 if(tab===3)return card('核验记录',table('时间 主题 处理方式 分级变化 适用范围 依据与限制',c.audit.map(x=>[time(x.stamp),esc(prose(x.title)),esc(x.actor),esc(x.prev+' → '+x.grade),esc(prose(x.scope)),esc(prose(x.why))])),'最近 50 条。知识等级与同步结果分别记录。')
 if(tab!==4)return ''
 const controls='<div class="vfilters">'+groups.map(k=>'<button data-mode="'+k+'" aria-pressed="'+(k===filterMode)+'">'+k+' · '+size(k)+'</button>').join('')+'</div><input id="vquery" type="search" aria-label="查找复核记录" placeholder="搜索主题、原始标题或证据摘录" value="'+esc(checkQuery)+'">'
 const log=table('提交时间 主题 处理结果',c.log.map(r=>[time(r.stamp),esc(prose(r.title)),esc(choices[r.action]||'已记录')]),'暂无人工操作。')
 return card('知识分级与复核',controls+'<div id="vlist">'+reviewList()+'</div>','只需决定今后的产品规则或偏好。同一条目可能同时有历史经验和待验证线索，筛选数量不相加。')+card('人工决策记录',log)
 function reviewList(){
  return pager('reviews')+(xs.map(r=>'<details class="decision" data-key="'+esc(r.id)+'" data-id="'+esc(r.v)+'"><summary>'+tag(r.mode,'muted')+' '+esc(prose(r.title,'知识条目'))+' · '+esc(project(r.p))+' · '+esc(r.kind)+'</summary>'+small(time(r.stamp)+' · '+r.cloud)+'<p>'+esc(r.why)+'</p><div class="proof">正在读取依据…</div></details>').join('')||empty(filterMode==='需要你决策'&&!checkQuery?'目前没有需要你决定的事项。可切换到“全部”查看自动核查记录。':'当前筛选下没有记录。'))
 }
}
function reviewBody(r){
   const actions=r.status==='decision'?Object.keys(choices).map(k=>'<button data-review="'+k+'" data-ticket="'+esc(r.v)+'">'+choices[k]+'</button>').join(' '):''
   const proof=r.proof.map(x=>'<p><b>'+esc(prose(x.title,'历史资料'))+' · '+esc(x.role)+'</b></p><blockquote>'+esc(x.quote)+'</blockquote>').join('')
   const facts=r.claims.map(x=>'<div class="vfact">'+tag(x.grade)+' '+esc(x.claim)+small(x.scope+' · '+x.actor)+small(x.gap)+'</div>').join('')
 return (r.status==='decision'?'<p>今后是否采用下面这条规则？确认后仅限本项目生效。无法判断将等待新证据，暂缓会保留记录，拒绝后不再引用。</p>':'')+(r.finding?'<p><b>AI 核查意见</b>　'+esc(r.finding)+'</p>':'')+facts+'<h3>原始依据</h3>'+(proof||empty('原引用版本未匹配，已暂停自动引用。'))+'<div class="actions">'+actions+'</div>'
}
const choices={approve:'确认今后采用',unknown:'无法判断',hold:'暂缓',reject:'拒绝收录'}
document.addEventListener('click',e=>{const b=e.target.closest('[data-mode]');if(b){filterMode=b.dataset.mode;offsets.reviews=0;refresh()}})
async function reviewEntry(b){
 const r=a.capture.items.find(x=>x.v===b.dataset.ticket)
 if(!r){connection('证据版本已变化，请刷新核对。');return}
 const action=b.dataset.review
 if(!window.confirm(choices[action]+'？'+(action==='approve'?'只记录今后选择，不代表历史实现已验证。':'保留原资料，不会删除云端笔记。')))return
 b.disabled=true
 const res=await fetch('/api/review',{method:'POST',headers:{Authorization:'Bearer '+key,'Content-Type':'application/json'},body:JSON.stringify({id:r.id,v:r.v,p:r.p,action})})
 await refresh()
 connection(res.ok?'决定已保存。':'依据或状态可能已变化，请刷新核对。')
}
$('#legacy')?.addEventListener('click',()=>location.replace('/?legacy=1'))
select(0)
setInterval(()=>{if(!document.hidden&&!$('dialog').open&&!['find','vquery'].includes(document.activeElement.id))refresh(true)},5000)
