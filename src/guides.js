'use strict'
const gbtn=(op,id,title)=>'<button data-g="'+op+'" data-ref="'+esc(id)+'">'+esc(title)+'</button>'
const guideTab={catalog:2,updates:3,diagnostics:4}
let gstate,guideVersion=0
const gTime=x=>x?time(x):'—'
async function gcall(action,data={}){
 const r=await fetch('/api/guides',{method:'POST',headers:{Authorization:'Bearer '+key,'Content-Type':'application/json'},body:JSON.stringify({...data,action})})
 const v=await r.json().catch(()=>({}))
 if(!r.ok)throw Error(v.error||'操作未完成，请核对配置或刷新后再试。')
 return v
}
const gt=(heads,rows)=>'<div class="scroll"><table><thead><tr>'+heads.map(h=>'<th>'+h+'</th>').join('')+'</tr></thead><tbody>'+rows.map(row=>'<tr>'+row.map(x=>'<td>'+x+'</td>').join('')+'</tr>').join('')+'</tbody></table></div>'
const gcard=(title,html)=>'<article class="gcard"><h2>'+title+'</h2>'+html+'</article>'
function gfield(name,label,v,type='text',range=''){
 return '<label>'+label+(type==='area'?'<textarea rows="3" name="'+name+'">'+esc(v)+'</textarea>':'<input name="'+name+'" type="'+type+'" value="'+esc(v)+'" '+range+'>')+'</label>'
}
const gcheck=v=>'<label><input type="checkbox" name="enabled" '+(v?'checked':'')+'> 启用</label>'
function gmodal(title,body){
 $('dialog h2').textContent=title
 $('#detail').innerHTML='<div class="gbody">'+body+'<p id="gmsg" role="status"></p></div>'
 if(!$('dialog').open)$('dialog').showModal()
}
function gedit(m){
 if(m.project==='AgentTools'&&m.id){
  gmodal('印象笔记知识库','<form id="gform"><input type="hidden" name="id" value="'+esc(m.id)+'"><input type="hidden" name="project" value="AgentTools"><input type="hidden" name="roots" value=""><p>Agent 工具流 · 试点模块</p><p>'+esc(m.scope)+'</p>'+gcheck(m.enabled)+'</form>'+gbtn('preview','','预览资料')+gbtn('module','','保存模块')+'<pre id="gpreview"></pre>')
  return
 }
 gmodal(m.id?'编辑模块':'新增模块','<form id="gform"><input type="hidden" name="id" value="'+esc(m.id||'')+'"><label>项目<select name="project">'+['ProjectW','IClient'].map(p=>'<option '+(m.project===p?'selected':'')+'>'+p+'</option>').join('')+'</select></label>'+gfield('name','模块名称',m.name||'')+gfield('scope','职责和业务边界',m.scope||'','area')+gfield('terms','业务别名与符号（空格分隔）',m.terms||'')+gfield('roots','项目相对路径（每行一个，留空尝试发现）',(m.roots||[]).join('\n'),'area')+gfield('exclude','排除关键词',m.exclude||'')+gcheck(m.enabled!==false)+'</form>'+gbtn('preview','','预览资料')+gbtn('module','','保存模块')+'<pre id="gpreview"></pre>')
}
async function gload(auto){
 if(auto&&(tab!==guideTab.updates||document.activeElement.closest('#view')||$('dialog').open))return
 const n=++guideVersion,t=tab
 try{
 const v=await gcall('list')
 if(n!==guideVersion||tab!==t)return
 gstate=v
 if(!$('#project').querySelector('option[value="AgentTools"]'))$('#project').add(new Option('Agent 工具流','AgentTools'))
 const p=$('#project').value,ok=m=>!p||m.project===p,s=v.schedule
 let html=''
 if(t===guideTab.catalog){
  html=catalogShell()
 }else if(t===guideTab.updates){
  const issues=(v.issues||[]).filter(x=>!x.ignored)
  const issueRows=items=>items.map(x=>{
   const ref=x.doc+'|'+x.run
   const link=v.docs.some(d=>d.id===x.doc)?gbtn('read',x.doc,'查看文章'):''
   const actions='<div class="gactions issue-actions">'+link+gbtn('retry',ref,'立即重试')+(x.run?gbtn('ignore',ref,'忽略本次'):'')+'</div>'
   return [esc(x.title),esc(x.kind),esc(x.sections.join('、')||'整篇'),esc(x.reason)+(x.count?' · 连续 '+x.count+' 批':''),actions]
  })
  const active=issues.filter(x=>x.kind!=='待核实'),waiting=issues.filter(x=>x.kind==='待核实')
  const issueTable=xs=>gt(['文章','状态','章节','原因','操作'],issueRows(xs))
  const batchRows=v.runs.map(r=>{
   const fixed=(r.resolved||[]).map(x=>esc(x.doc+' 已由第 '+x.run+' 批解决')).join('<br>')
   return ['#'+r.id+' · '+gTime(r.start),esc(r.type),esc(r.status||r.phase),r.calls,r.tokens,esc(r.reason)+(fixed?'<p>'+fixed+'</p>':''),gbtn('updates',r.id,'更新详情')]
  })
  html=gcard('维护计划 · '+(s.enabled?'下次 '+gTime(v.due):'已暂停'),
    gbtn('settings','','调整定时计划与额度')+gbtn('runAll','','立即运行全部模块')+gbtn('toggle_debug','',v.debug?'更新调试已开启 · 关闭':'更新调试已关闭 · 开启')+
    '<p>'+(s.workdays?'周一至周五 ':'每 '+s.weeks+' 周，星期'+('一二三四五六日'[s.weekday])+' ')+String(s.hour).padStart(2,'0')+':'+String(s.minute).padStart(2,'0')+
    ' 更新模块。检索时核对命中章节，未解决的问题随定时更新重试。每日预算 '+Number(v.dailyTokens).toLocaleString('zh-CN')+' Token，最多 '+v.dailyCalls+' 次调用。手动更新不受本地预算限制，仍计入用量。</p>')+
    gcard('当前问题 · '+active.length,(active.length?'<div class="issue-list">'+issueTable(active)+'</div><p>忽略只关闭本批提醒，下次更新会重试。人工冲突请先核对待合并版本。</p>':'<p>暂无失败或待处理的问题。</p>')+(waiting.length?'<details><summary>待核实 · '+waiting.length+' 篇，随下次更新处理</summary>'+issueTable(waiting)+'</details>':''))+
    gcard('批次记录',gt(['批次与开始时间','类型','结果','调用','Token','说明','详情'],batchRows)+
    '<details><summary>最近提炼步骤</summary>'+gt(['模块','步骤','状态','时间'],v.jobs.map(r=>[esc(r.m),esc(r.k),esc(r.phase),gTime(r.stamp)]))+'</details>')
 }else if(t===guideTab.diagnostics){
  const hits=v.hits.filter(ok)
  html=gcard('最近检索 · '+hits.length+' 条','<p>只检索 L1 和 L2。依赖有变化时提示核对本地文件。</p>'+gt(['时间','项目','文档','章节','状态','毫秒','字数'],hits.map(r=>[gTime(r.stamp),esc(r.project),esc(v.docs.find(z=>z.id===r.id)?.title||r.id),esc(r.section),esc(r.state),r.ms,r.chars])))
 }
 $('#view').innerHTML=html;if(t===guideTab.catalog)catalogMount(v);$('#warn').textContent='';$('#sync').textContent='项目知识 · L1 / L2　　L3 已暂停';connection('')
 }catch(e){connection(e.message)}
}
// The selection survives global searches and refreshes (including closing a detail dialog).
const catalog={project:'',module:'',local:false,query:'',full:false,folded:new Set(),filteredFolds:new Set(),filter:'',overview:false,treeTop:0}
const catalogProject=p=>p==='AgentTools'?'Agent 工具流':p
function catalogMark(text,q){
 const s=String(text??'')
 if(!q)return esc(s)
 const words=(Array.isArray(q)?q:[q]).filter(Boolean).sort((a,b)=>b.length-a.length)
 if(!words.length)return esc(s)
 const re=new RegExp(words.map(w=>w.replace(/[.*+?^${}()|[\]\\]/g,'\\$&')).join('|'),'giu')
 let out='',start=0
 for(const match of s.matchAll(re)){
  out+=esc(s.slice(start,match.index))+'<mark>'+esc(match[0])+'</mark>'
  start=match.index+match[0].length
 }
 return out+esc(s.slice(start))
}
function catalogRow(d,q,snippet){
 const label=d.flag||({published:'已发布',ready:'待发布',protected:'保护中'}[d.state]||d.state)
 const url=d.url?.startsWith('evernote:///view/')?'<a href="'+esc(d.url)+'">打开印象笔记 ↗</a>':''
 return `<div class="gdoc">
  <div class="gmeta"><span class="tag">L${esc(d.level)}</span>
   <span>${esc(catalogProject(d.project))} / ${catalogMark(d.moduleName,q)}</span>
   <small>v${esc(d.version)} · ${esc(gTime(d.stamp))} · ${esc(label)}</small></div>
  <h3><button data-g="read" data-ref="${esc(d.id)}">${catalogMark(d.title,q)}</button></h3>
  <p data-summary="${esc(d.id)}">${catalogMark(d.summary||'正在核对摘要…',q)}</p>
  ${snippet?'<div class="gsnippet">正文 · '+catalogMark(snippet,q)+'</div>':''}
  <div class="gops">${gbtn('read',d.id,'正文与依据')}${gbtn('mirror',d.id,'更新本地镜像')}${url}</div>
 </div>`
}
function moduleActions(m){
 return '<div class="gactions">'+gbtn('edit',m.id,'编辑模块')+
  (m.enabled?gbtn('run',m.id,'更新本模块'):'')+'</div>'
}
function moduleStatus(m){
 return m.enabled?'<span class="tag">已启用</span>':'<span class="tag muted">已暂停</span>'
}
function moduleScope(text){
 if(!text||text.length<=64)return esc(text)
 return '<details class="gscopeText"><summary><span>'+esc(text.slice(0,60))+'…</span></summary><p>'+esc(text)+'</p></details>'
}
function moduleOverview(items){
 if(!items.length)return '<div class="empty">该目录暂无已配置的模块。</div>'
 return gt(['模块','职责','状态','最近检查','操作'],items.map(m=>[
  '<button class="link" data-open-module="'+esc(m.id)+'">'+esc(m.name)+'</button><br><small>'+esc(catalogProject(m.project))+'</small>',
  moduleScope(m.scope),moduleStatus(m),esc(gTime(m.stamp)),moduleActions(m)
 ]))
}
function catalogMount(v){
 const state=catalog,root=$('#catalog')
 const modules=new Map(v.modules.map(m=>[m.id,m]))
 for(const d of v.docs)if(!modules.has(d.m))modules.set(d.m,{id:d.m,name:d.m||'未归类',project:d.project})
 const docs=v.docs.map(d=>({...d,moduleName:modules.get(d.m).name}))
 const projects=new Map()
 for(const m of modules.values()){
  if(!projects.has(m.project))projects.set(m.project,[])
  projects.get(m.project).push(m)
 }
 if(!projects.has(state.project)){state.project='';state.local=false}
 if(modules.get(state.module)?.project!==state.project)state.module=''
 const input=$('#gquery'),full=$('#gfull'),scope=$('#gscope'),tree=$('#gtree')
 const title=$('#gtitle'),count=$('#gcount'),list=$('#glist')
 input.value=state.query
 full.checked=state.full
 let previews
 function checkVisible(){
  previews?.disconnect()
  if(!list.isConnected||state.query.trim())return
  const load=async nodes=>{
   for(let i=0;i<nodes.length;i+=16){
    const group=nodes.slice(i,i+16).filter(x=>x.isConnected)
    if(!group.length)continue
    try{
     const res=await gcall('summaries',{ids:group.map(x=>x.dataset.summary)})
     for(const node of group)node.textContent=res.items[node.dataset.summary]||'摘要待核实'
    }catch{for(const node of group)node.textContent='摘要暂时无法核实'}
   }
  }
  const nodes=[...list.querySelectorAll('[data-summary]')]
  if(!window.IntersectionObserver)return load(nodes)
  previews=new IntersectionObserver((entries,obs)=>{
   const nodes=entries.filter(x=>x.isIntersecting).map(x=>x.target)
   for(const node of nodes)obs.unobserve(node)
   load(nodes)
  })
  for(const node of nodes)previews.observe(node)
 }
 let timer,version=0,matches=[],snippets=new Map(),status=''
 function node(p,m,name,q=''){
  return `<button class="gnode" data-project="${esc(p)}" data-module="${esc(m)}"><span>${catalogMark(name,q)}</span><b></b></button>`
 }
 const filter=$('#gfilter'),nodes=$('#gnodes'),tools=$('#gtools'),info=$('#ginfo')
 filter.value=state.filter
 const filteredFolds=state.filteredFolds
 function renderTree(){
  const q=state.filter.trim(),needle=q.toLowerCase(),folds=q?filteredFolds:state.folded
  const branches=[]
  for(const [p,items] of projects){
   const visible=q?items.filter(m=>m.name.toLowerCase().includes(needle)):items
   if(!visible.length)continue
   const closed=folds.has(p)
   branches.push(`<div class="gbranch"><div class="gparent">
    <button data-fold="${esc(p)}" aria-label="展开或收起 ${esc(catalogProject(p))}" aria-expanded="${!closed}">›</button>
    ${node(p,'',catalogProject(p))}</div>
    <div class="gchildren" ${closed?'hidden':''}>${visible.map(m=>node(p,m.id,m.name,q)).join('')}</div></div>`)
  }
  nodes.innerHTML=node('','','全部目录')+(branches.join('')||'<div class="empty">没有匹配的模块</div>')
  updateNodes()
 }
 function updateNodes(){
  const p=state.local?state.project:'',m=state.local?state.module:''
  const totals=new Map()
  const add=k=>totals.set(k,(totals.get(k)||0)+1)
  const results=state.overview?docs:matches
  for(const d of results){add('p:'+d.project);add('m:'+d.m)}
  for(const b of nodes.querySelectorAll('.gnode')){
   const k=b.dataset
   b.setAttribute('aria-pressed',String(k.project===p&&k.module===m))
   const n=k.module?totals.get('m:'+k.module):k.project?totals.get('p:'+k.project):results.length
   const outside=state.query.trim()&&!state.overview&&p&&
    (k.project!==p||(m&&k.module!==m))
   b.querySelector('b').textContent=status||outside?'–':n||0
  }
 }
 function filterModules(){
  state.filter=filter.value
  filteredFolds.clear()
  renderTree()
  tree.scrollTop=0
 }
 filter.oninput=e=>{if(!e.isComposing)filterModules()}
 filter.addEventListener('compositionend',filterModules)
 tree.onscroll=()=>{state.treeTop=tree.scrollTop}
 function render(){
  const q=state.query.trim(),p=state.local?state.project:'',m=state.local?state.module:''
  updateNodes()
  scope.value=state.local?'current':'all'
  scope.options[1].disabled=!state.project
  const path=[catalogProject(state.project),modules.get(state.module)?.name].filter(Boolean).join(' / ')
  scope.options[1].textContent=path?'当前目录 · '+(modules.get(state.module)?.name||path):'当前目录'
  const rows=matches.filter(d=>(!p||p===d.project)&&(!m||m===d.m))
  title.textContent=p?path:'全部目录'
  const current=m&&v.modules.find(item=>item.id===m&&item.project===p)
  const overview=state.overview&&!m
  $('#gbar').hidden=overview
  $('#gviews').hidden=!!m
  for(const b of $('#gviews').querySelectorAll('button'))b.setAttribute('aria-pressed',String(overview===(b.dataset.view==='modules')))
  tools.innerHTML=current?moduleActions(current):(!m&&p!=='AgentTools'?gbtn('new',p,'＋ 新增模块'):'')
  info.hidden=!current
  info.innerHTML=current?`<div class="gmeta">${moduleStatus(current)}<span>最近检查 ${esc(gTime(current.stamp))}</span></div><p>${esc(current.scope)}</p>`:''
  if(overview){
   const items=v.modules.filter(item=>!p||item.project===p)
   count.textContent=items.length+' 个模块'
   list.innerHTML=moduleOverview(items)
   return
  }
  count.textContent=status||((q?'匹配 ':'共 ')+rows.length+' 篇')
  list.innerHTML=status?'':rows.length?rows.map(d=>catalogRow({...d,summary:snippets.get(d.id)?.summary||d.summary},snippets.get(d.id)?.marks||q,snippets.get(d.id)?.snippet)).join(''):
   '<div class="empty">'+(q?'未找到匹配的知识，请更换关键词或清空搜索。':'该目录暂无知识。')+'</div>'
  checkVisible()
 }
 function search(){
  const q=state.query.trim(),id=++version
  clearTimeout(timer)
  snippets=new Map()
  if(state.overview||!q){matches=docs;status='';render();return}
  status=state.full?'正在搜索正文…':'正在搜索…'
  render()
  timer=setTimeout(async()=>{
   if(!root.isConnected)return
   try{
    const result=await gcall('catalog_search',{q,full:state.full,
      project:state.local?state.project:'',module:state.local?state.module:''})
    if(id!==version||!root.isConnected)return
    const byId=new Map(docs.map(d=>[d.id,d]))
    snippets=new Map(result.items.map(x=>[x.id,x]))
    matches=result.items.map(x=>byId.get(x.id)).filter(Boolean)
    status=''
   }catch{
    if(id!==version||!root.isConnected)return
    matches=[]
    status='搜索失败，请刷新重试。'
   }
   render()
  },180)
 }
 function change(){
  state.query=input.value
  search()
 }
 input.oninput=e=>{if(!e.isComposing)change()}
 input.addEventListener('compositionend',change)
 full.onchange=()=>{state.full=full.checked;search()}
 scope.onchange=()=>{state.local=scope.value==='current';search()}
 $('#gclear').onclick=()=>{input.value='';change();input.focus()}
 function choose(project,module){
  state.project=project
  state.module=module
  state.local=!!project
  if(module){state.overview=false;state.folded.delete(project)}
  search()
 }
 $('#gviews').onclick=e=>{
  const b=e.target.closest('[data-view]')
  if(!b)return
  state.overview=b.dataset.view==='modules'
  search()
 }
 list.onclick=e=>{
  const b=e.target.closest('[data-open-module]')
  if(!b)return
  const m=v.modules.find(item=>item.id===b.dataset.openModule)
  if(!m)return
  filteredFolds.delete(m.project)
  if(!m.name.toLowerCase().includes(state.filter.trim().toLowerCase()))filter.value=state.filter=''
  renderTree()
  choose(m.project,m.id)
  nodes.querySelector('[aria-pressed=true]')?.scrollIntoView({block:'nearest'})
 }
 nodes.onclick=e=>{
  const b=e.target.closest('button')
  if(!b)return
  const {fold,project,module}=b.dataset
  if(fold!==undefined){
   const children=b.closest('.gbranch').querySelector('.gchildren')
   children.hidden=!children.hidden
   b.setAttribute('aria-expanded',String(!children.hidden))
   const folds=state.filter.trim()?filteredFolds:state.folded
   if(children.hidden)folds.add(fold)
   else folds.delete(fold)
   return
  }
  choose(project,module)
 }
 renderTree()
 tree.scrollTop=state.treeTop
 search()
}
function catalogShell(){
 return `<div id="catalog">
  <article id="gtree" aria-label="项目和模块">
   <div class="gfilterbar"><input id="gfilter" type="search" maxlength="128" placeholder="筛选模块" aria-label="筛选模块"></div>
   <div id="gnodes"></div>
  </article>
  <article class="gresults">
   <div class="gheading">
    <div class="gpath"><h2 id="gtitle"></h2><span id="gcount" role="status"></span></div>
    <div id="gtools"></div>
    <div id="ginfo" hidden></div>
   </div>
   <div id="gviews" role="group" aria-label="目录视图">
    <button data-view="docs">知识列表</button><button data-view="modules">模块概览</button>
   </div>
   <div id="gbar" class="gbar" role="search">
    <input id="gquery" type="search" maxlength="256" placeholder="搜索标题、模块名或摘要" aria-label="搜索知识">
    <select id="gscope" aria-label="搜索范围"><option value="all">全部目录</option><option value="current">当前目录</option></select>
    <label><input id="gfull" type="checkbox">全文搜索</label>
    <button id="gclear">清空</button>
   </div>
   <div id="glist"></div>
  </article>
 </div>`
}

document.addEventListener('click',async e=>{
 const b=e.target.closest('[data-g]');if(!b)return
 const op=b.dataset.g,id=b.dataset.ref,s=gstate.schedule;b.disabled=true
 try{
  if(op==='ignore'||op==='retry'){
   const [doc,run]=id.split('|')
   const r=await gcall(op,{id:doc,run:Number(run)})
   await gload(false);connection(r.msg);return
  }
  if(op==='updates'){
   const data=await gcall('updates',{id})
   return gmodal('更新详情 · 批次 '+id,data.items.map(grun).join('<hr>')||'该批次未记录明细')
  }
  if(op==='runDiff'){
   const [k,v]=id.split('|'),pre=b.nextElementSibling
   if(!pre.hidden){pre.hidden=true;return}
   pre.textContent=(await gcall('diff',{id:k,v})).text||'正文未变化'
   pre.hidden=false;return
  }
  if(op==='new')return gedit({project:id})
  if(op==='edit'||op==='run'){
   const m=id&&gstate.modules.find(m=>m.id===id)
   if(tab!==guideTab.catalog||!m)throw Error('模块已不可用，请刷新目录。')
   if(op==='edit')return gedit(m)
   if(!m.enabled)throw Error('该模块已暂停。')
  }
  if(op==='runAll'&&tab!==guideTab.updates)throw Error('请从更新任务运行全部模块。')
  if(op==='settings'){
   const period='<label>模块更新周期<select name="workdays"><option value="0">按周</option><option value="1" '+(s.workdays?'selected':'')+'>工作日（周一至周五）</option></select></label>'
   gmodal('定时更新','<form id="gform">'+gcheck(s.enabled)+period+[['weeks','每隔几周',1,52],['weekday','星期（0 周一至 6 周日）',0,6],['hour','小时',0,23],['minute','分钟',0,59],['calls','每批最多调用',1,500],['tokens','每批 Token 上限',30000,10000000],['seconds','最长秒数',60,86400]].map(([k,title,a,z])=>gfield(k,title,s[k],'number','min="'+a+'" max="'+z+'" required')).join('')+'</form>'+gbtn('schedule','','保存计划'))
   const fields=$('#gform').elements
   const toggle=()=>{for(const k of ['weeks','weekday'])fields[k].closest('label').style.display=fields.workdays.value==='1'?'none':''}
   fields.workdays.addEventListener('change',toggle)
   toggle()
   return
  }
  if(op==='read'){
   const d=await gcall('detail',{id})
   return gmodal(d.title,(d.state==='protected'?'<p>人工保护中，先核对云端和待合并版本。</p>'+gbtn('mirror',d.id,'核对后更新本地镜像'):'')+(d.conflict?.length?'<details><summary>待合并版本 · 请核对后编辑云端正文并更新镜像</summary>'+d.conflict.map(x=>'<h3>'+esc(x.heading)+'</h3><p>'+esc(x.body)+'</p>').join('')+'</details>':'')+d.body.map(a=>'<h3>'+esc(a.heading)+'</h3><div class="gtext">'+esc(a.body)+'</div><details><summary>查看依据</summary>'+d.refs.filter(r=>r.section===a.key).map(r=>'<p>'+esc(r.kind+' · '+r.loc)+'</p>').join('')+'</details>').join('')+'<h3>历史版本</h3>'+d.versions.map(z=>gbtn('diff',id+'|'+z.v,'v'+z.v+' · '+z.origin+' '+gTime(z.stamp))).join('')+'<pre id="gdiff"></pre>')
  }
  if(op==='diff'){const [k,v]=id.split('|');$('#gdiff').textContent=(await gcall('diff',{id:k,v})).text||'正文未变化';return}
  let data={id}
  if(['module','schedule','preview'].includes(op)){
   const f=$('#gform');if(!f.reportValidity())return
   data=Object.fromEntries(new FormData(f));data.enabled=!!data.enabled
   if(op!=='schedule')data.roots=data.roots.split(/\r?\n/).map(x=>x.trim()).filter(Boolean)
  }
  const r=await gcall(op==='runAll'?'run':op,data)
  if(op==='preview'){$('#gpreview').textContent=JSON.stringify(r.counts)+'\n'+r.files.join('\n');return}
  // The dialog close handler already refreshes the active view.
  if(op==='module'||op==='schedule')$('dialog').close()
  else if(tab>=guideTab.catalog)await gload(false)
  connection(r.msg)
 }catch(ex){if($('dialog').open&&$('#gmsg'))$('#gmsg').textContent=ex.message;else connection(ex.message)}
 finally{b.disabled=false}
})

function gpublication(value){
 const labels={created:'已创建',updated:'已更新',protected:'已保护',unchanged:'未变',recovered:'已回读确认',failed:'失败',disabled:'未启用',empty:'暂无文档'}
 return labels[value]||value
}
function grun(item){
 const docs=item.docs
 const count=s=>docs.filter(d=>d.result===s).length
 const cloud=typeof item.cloud==='string'?item.cloud:Object.entries(item.cloud).map(([k,v])=>(k.startsWith('map ')?'地图'+gpublication(k.slice(4)):gpublication(k))+' '+v).join(' · ')
 const rows=item.sources.map(x=>[esc(x.state),esc(x.loc),esc(x.before||'—')+' → '+esc(x.after||'—')])
 const sources='<details><summary>来源变化 · '+rows.length+' 个片段</summary>'+gt(['操作','位置','内容摘要值'],rows)+'</details>'
 const summary='<p>处理 '+docs.length+' 篇　独立复核通过 '+docs.filter(d=>d.review==='通过').length+' 篇　新增 '+count('首次生成')+' 篇　正文更新 '+count('正文更新')+' 篇</p>'
 const usage=(item.usage||[]).length?'<details><summary>模型调用 · '+item.usage.length+' 次</summary>'+gt(['步骤','状态','Token'],item.usage.map(x=>[esc(x.stage),esc(x.state),x.tokens]))+'</details>':''
 const parts=docs.map(d=>{
  const sec=d.changes.map(x=>'<li>'+esc(x.state+' · '+x.name)+'</li>').join('')
  const refs=Object.entries(d.refs).map(([k,v])=>'<p>'+esc(k+' · '+v.join('、'))+'</p>').join('')
  const prior=Object.entries(d.previousRefs||{}).map(([k,v])=>'<p>'+esc(k+' · '+v.join('、'))+'</p>').join('')
  const why=item.sources.filter(x=>d.affected.includes(x.id)).map(x=>esc(x.loc)).join('、')
  return '<section class="gdoc"><h3>'+esc(d.title)+'</h3><p>'+esc(d.status||'')+' · '+esc(d.reason)+' · '+esc(d.result)+' · v'+d.before+' → v'+d.after+'</p><p>独立复核 '+esc(d.review)+'　云端 '+esc(gpublication(d.cloud||'未发布'))+'</p>'+(d.error?'<p role="alert">'+esc(d.error)+'</p>':'')+(d.fromRun?'<p>原问题来自第 '+esc(d.fromRun)+' 批 · '+esc(d.priorReason||'')+'</p>':'')+(why?'<p>变化的引用 · '+why+'</p>':'')+'<ul>'+sec+'</ul>'+(d.after!==d.before?gbtn('runDiff',d.id+'|'+d.after,'查看正文差异')+'<pre hidden></pre>':'')+(refs||prior?'<details><summary>章节依据</summary><h4>更新后</h4>'+refs+'<h4>更新前</h4>'+prior+'</details>':'')+'</section>'
 }).join('')
 const repairs=(item.repairs||[]).map(r=>'<p>自动修正第 '+esc(r.round)+' 轮 · '+esc(r.targets.join('、'))+' · '+esc(r.issues)+' 项问题 · '+esc(r.state)+'</p><p>'+esc((r.findings||[]).join('、'))+'</p><p>'+esc((r.evidence||[]).length?'补充依据 · '+r.evidence.join('、'):'')+'</p>').join('')
 return '<h3>'+esc(item.module)+' · '+esc(item.phase)+'</h3>'+summary+usage+repairs+'<p>发布 · '+esc(cloud)+'</p>'+(item.error?'<p role="alert">'+esc(item.error)+'</p>':'')+sources+parts
}

// Conversation intake uses the same authenticated route as the guide catalog.
;(() => {
 let scope,preview,rid,offset=0,pending=false
 const button=(op,label,id='')=>'<button data-intake="'+op+'" data-ref="'+esc(id)+'">'+esc(label)+'</button>'
 const box=document.createElement('dialog')
 box.id='intake'
 document.body.append(box)
 const pane=html=>{
   box.innerHTML='<header><h2>指定收录</h2><div>'+button('list','收录任务')+button('exit','关闭 ×')+'</div></header><section>'+html+'</section><p role="alert"></p>'
   if(!box.open)box.showModal()
   box.scrollTop=0
 }
 const read=async(op,args={})=>gcall('intake_'+op,args)
 const start=async(sid,tid)=>{
   const p=await read('preview',{sid})
   scope={sid}
   pane('<h3>选择内容</h3><p>'+esc(p.notice)+'</p>'+
    '<label>会话编号 <input id="ixSid" value="'+esc(sid)+'"></label>'+button('load','载入会话')+
    '<label>限定项目 <select id="ixProject"><option value="">会话相关项目</option>'+[...new Set(Object.values(p.projects))].map(v=>'<option>'+esc(v)+'</option>').join('')+'</select></label>'+
    '<label>限定模块 <select id="ixModule"><option value="">自动识别</option>'+
     Object.entries(p.modules).map(([k,v])=>'<option value="'+esc(k)+'">'+esc(v)+'</option>').join('')+'</select></label>'+
    '<label>指定知识点，每行一项。留空时按轮次处理<textarea id="ixFocus" rows="3"></textarea></label>'+
    '<details open><summary>已索引 '+Object.keys(p.turns).length+' 轮 · '+button('all','全选')+button('none','清空')+'</summary>'+
    Object.entries(p.turns).map(([t,q])=>'<label><input type="checkbox" name="ixTurn" value="'+esc(t)+'" '+(!tid||tid===t?'checked':'')+'>'+esc(q||t)+'</label>').join('')+
    '</details>'+button('preview','核对归属'))
 }
 const review=async()=>{
   const all=[...box.querySelectorAll('[name=ixTurn]')],turns=all.filter(e=>e.checked).map(e=>e.value)
   if(!turns.length)throw Error('请先选择已索引的轮次。')
   scope={sid:scope.sid,project:$('#ixProject').value,module:$('#ixModule').value,turns:turns.length===all.length?[]:turns,focus:$('#ixFocus').value.split('\n').map(x=>x.trim()).filter(Boolean)}
   preview=await read('preview',scope)
   pane('<h3>核对归属</h3><p>已索引至 '+esc(preview.cutoff)+' · '+(preview.confirm?'请确认分组，发布审批另行处理。':'普通补充复核通过后自动发布。')+'</p>'+
    preview.items.map(i=>'<label>'+esc(i.point)+'<small>'+esc(i.project)+' · '+i.sources.length+' 轮</small><select data-ix="'+esc(i.id)+'">'+
      i.choices.map(m=>'<option value="'+esc(m)+'">'+esc(preview.modules[m])+'</option>').join('')+'<option value="">跳过</option></select></label>').join('')+
    preview.excluded.map(e=>'<p>排除 '+esc(e.point||e.turn)+' · '+esc(e.reason)+'</p>').join('')+
    button('back','重选')+(preview.items.length?button('submit','确认归属并送审'):'没有可提交的内容'))
 }
 const show=t=>{
   rid=t.id
   pane('<h3>'+esc(t.state)+' · '+esc(t.entry)+'</h3><small>'+esc(t.id)+'</small><p>'+esc(t.error)+'</p>'+
     (t.stale?'<p>审批已更新，请重新核对差异。</p>':'')+button('get','刷新进度',rid)+
     (t.items.some(i=>['排队中','处理中','需处理','本地已写入','部分发布'].includes(i.state))?button('retry','继续未完成项',rid):'')+
     t.items.map(i=>'<article><b>'+esc(i.point)+'</b><p>'+esc(i.m)+' · '+esc(i.state)+' · '+esc(i.reason)+'</p>'+
       i.result.map(r=>'<p>'+esc(r.outcome)+' · '+esc(r.title)+' / '+esc(r.heading)+' · v'+r.version+'<br>'+esc(r.quote)+'<br><small>'+esc(r.refs.join(' · '))+'</small></p>').join('')+
       '<details><summary>来源与发布记录</summary><pre>'+esc(i.sources.map(s=>s[2]).join('\n'))+'\n发布尝试 '+(i.attempts||0)+' 次\n'+esc(JSON.stringify(i.cloud))+'</pre></details></article>').join('')+
     t.groups.map(g=>'<article><h3>'+esc(g.state)+' · '+esc(g.risk.join(' / '))+'</h3><p>'+esc(g.basis.join(' · '))+'</p><details '+(g.state==='待确认'?'open':'')+'><summary>查看关联差异</summary><pre>'+esc(g.diff.join('\n'))+'</pre></details>'+
       (g.state==='待确认'?button('approve','批准本组',g.gid+' '+g.revision)+button('reject','拒绝本组',g.gid+' '+g.revision):'')+'</article>').join(''))
 }
 const list=async()=>{
   const t=await read('list',{pending,offset})
   pane(button('new','按会话编号收录')+button('pending',pending?'全部任务':'只看待确认')+
     (offset?button('prev','上一页'):'')+(t.tasks.length===100?button('next','下一页'):'')+
     (t.tasks.map(r=>'<p>'+button('get',r.state+' · '+time(r.stamp)+' · '+r.entry,r.id)+' '+esc(r.sid)+'</p>').join('')||'<p>暂无任务</p>'))
 }
 document.addEventListener('DOMContentLoaded',()=>$('.filters').insertAdjacentHTML('beforeend',button('list','收录任务')))
 document.addEventListener('click',async e=>{
   const b=e.target.closest('[data-intake]')
   if(!b)return
   const op=b.dataset.intake,id=b.dataset.ref
   b.disabled=true
   try{
     if(op==='exit')return box.close()
     if(op==='list'){offset=0;pending=false;return await list()}
     if(op==='pending'){pending=!pending;offset=0;return await list()}
     if(op==='next'||op==='prev'){offset+=op==='next'?100:-100;return await list()}
     if(op==='new')return pane('<label>会话编号 <input id="ixSid"></label>'+button('load','载入会话'))
     if(op==='choose')return await start(b.dataset.sid,b.dataset.tid)
     if(op==='load')return await start($('#ixSid').value.trim())
     if(op==='back')return await start(scope.sid)
     if(op==='all'||op==='none'){e.preventDefault();box.querySelectorAll('[name=ixTurn]').forEach(c=>c.checked=op==='all');return}
     if(op==='preview')return await review()
     if(op==='submit'){
       const selected=Object.fromEntries([...box.querySelectorAll('[data-ix]')].filter(s=>s.value).map(s=>[s.dataset.ix,s.value]))
       const changed=preview.items.some(i=>selected[i.id]!==i.module)
       return show(await read('submit',{...scope,version:preview.version,confirmed:true,...(changed?{selected}:{})}))
     }
     if(op==='approve'||op==='reject'){
       const [gid,revision]=id.split(' ')
       return show(await read('decide',{id:rid,gid,revision,decision:op}))
     }
     if(op==='get'||op==='retry')show(await read(op,{id}))
   }catch(err){
     if(!box.open)pane('')
     box.querySelector('[role=alert]').textContent=err.message
   }finally{b.disabled=false}
 })
})()
