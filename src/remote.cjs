// Dedicated NoteStore transport. No raw API data, tokens or arbitrary URLs in logs.
const fs = require('node:fs'), path = require('node:path'), os = require('node:os')
const base = path.join(os.homedir(),'.codex','yinxiang-auto-backup')
const req = require('node:module').createRequire(path.join(base,'package.json'))
const {Types,NoteStore} = req('evernote')
const tokfile=path.join(os.homedir(),'.config/yinxiang-skill/token')
const token=fs.existsSync(tokfile)?fs.readFileSync(tokfile,'utf8').trim():process.env.YX_AUTH_TOKEN
const shard=token?.match(/S=([a-z0-9_-]+):/i)?.[1]
if(!shard) process.exit(7)
const store=new (req('evernote/lib/stores').NoteStoreClient)({token,url:'https://app.yinxiang.com/shard/'+shard+'/notestore'})
const manual='a36b8cd4-4c44-478d-bf19-505ed3c74402', excluded='afab2641-d0d3-40ee-9359-4e1b331732c9'
const archives=['23123007-6877-4c0b-94ea-2f88a3f69268','1ebc76f2-aef2-4fcd-9823-ee32c026c549','da6eac3a-cf07-481c-873e-0326f1423e25']
const check=b=>{if(!b) throw Error('boundary')}
const meta=n=>({id:n.guid,title:n.title,rev:n.updateSequenceNum,book:n.notebookGuid,active:n.active})
const projectNames={'Agent工具流':'AI-Agent工具流-主题知识',ProjectW:'AI-ProjectW-主题知识',IClient:'AI-IClient-主题知识',Codex:'AI-Codex-工具与工作流'}
const pinned=new Map()
let account
const guid=s=>/^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i.test(s)
const esc=s=>String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;')
async function identity(){
 if(!account){
   const user=await new (req('evernote/lib/stores').UserStoreClient)({token,url:'https://app.yinxiang.com/edam/user'}).getUser()
   check(user.shardId===shard&&Number(user.id)>0)
   account=Number(user.id)
 }
 return account
}
const {classic,targets}=require('./links.cjs')
function rich(rows){
 const xml=rows.map(([kind,label,id])=>{
    const t=esc(label)
    if(kind==='a'){
     check(guid(id)&&id!==excluded&&account)
     return '<div><a href="'+classic(account,shard,id)+'">'+t+'</a></div>'
    }
    if(kind==='h')return '<h2>'+t+'</h2>'
    if(kind==='k')return '<div><b>'+t+'</b></div>'
    return '<div>'+t+'</div>'
 }).join('')
 return '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE en-note SYSTEM "http://xml.evernote.com/pub/enml2.dtd">\n<en-note>'+xml+'</en-note>'
}
async function topics(q){
 check(authorized)
 if(q.op==='identify'){await identity();return true}
 if(q.op==='openTopics'){
   const title=projectNames[q.group];check(typeof title==='string')
   const books=await store.listNotebooks()
   let book=books.find(b=>b.name===title)
   if(!q.expected && book)throw Error('unbound notebook')
   if(!book&&q.create&&!q.expected)book=await store.createNotebook(new Types.Notebook({name:title}))
   if(!book)return null
   check(!book.published&&!book.sharedNotebooks?.length&&guid(book.guid)&&![manual,...archives].includes(book.guid))
   check(q.expected===book.guid||(!q.expected&&q.create))
   pinned.set(book.guid,q.group);return book.guid
 }
 if(q.op==='writeGuide'){
   const group=pinned.get(q.book)
   check(group && q.book!==manual && Array.isArray(q.rows) && q.rows.length>2)
   check(/^L[12] · .{1,140}$/u.test(q.title) && q.rows[0][0]==='h' && q.rows[0][1]===q.title)
   check(q.rows.every(r=>['h','p','k','a'].includes(r[0])&&typeof r[1]==='string'&&r[1].length<12000))
   const content=rich(q.rows)
   if(q.create===true){
     check(!q.id&&!q.rev)
     return meta(await store.createNote(new Types.Note({notebookGuid:q.book,title:q.title,content})))
   }
   check(guid(q.id)&&q.id!==excluded&&Number.isSafeInteger(q.rev)&&q.rev>0)
   const n=await store.getNote(q.id,true,false,false,false)
   check(n.active&&n.notebookGuid===q.book&&n.guid===q.id&&n.title===q.title&&n.updateSequenceNum===q.rev&&!n.resources?.length)
   return meta(await store.updateNote(new Types.Note({guid:n.guid,title:q.title,content,updateSequenceNum:q.rev})))
 }
 if(q.op==='writeMap'){
   const group=pinned.get(q.book)
   check(group && q.book!==manual && Array.isArray(q.rows))
   const title='00 项目知识地图 · '+group
   check(q.rows[0]?.[0]==='h' && q.rows[0][1]===group+' · 项目知识地图')
   const content=rich(q.rows)
   if(q.create===true){
     check(!q.id && !q.rev)
     return meta(await store.createNote(new Types.Note({notebookGuid:q.book,title,content})))
   }
   check(guid(q.id) && q.id!==excluded && Number.isSafeInteger(q.rev) && q.rev>0)
   check(Number.isSafeInteger(q.version) && q.version>0)
   const legacy=title+' · v'+String(q.version).padStart(4,'0')+' 〔主题 map-'+group+' · '+q.version+'〕'
   const n=await store.getNote(q.id,true,false,false,false)
   check(n.guid===q.id && n.notebookGuid===q.book && n.active===true && !n.resources?.length)
   check(n.updateSequenceNum===q.rev && (n.title===title || n.title===legacy))
   check(!q.rows.some(([kind,,id])=>kind==='a' && id===q.id))
   return meta(await store.updateNote(new Types.Note({guid:n.guid,title,content,updateSequenceNum:q.rev})))
 }
 check(pinned.has(q.book)&&q.book!==manual&&q.op==='publish')
 check(q.title.includes('〔主题 ')&&q.title.length<168&&Array.isArray(q.rows))
 await identity()
 return meta(await store.createNote(new Types.Note({notebookGuid:q.book,title:q.title,content:rich(q.rows)})))
}
let authorized=false
async function action(q){
 if(q.op==='init'){
  authorized=false
  await identity()
  const signature=require('node:crypto').createHash('sha256').update(shard+'/'+account).digest('hex')
  check(signature===q.accountHash)
  authorized=true
  return {accountHash:signature}
 }
 check(authorized)
 if(['identify','openTopics','writeGuide','writeMap'].includes(q.op))return topics(q)
 check(q.book && ([manual,...archives].includes(q.book)||pinned.has(q.book)))
 if(q.op==='list'){
  let list=[]
  do{
   const a=await store.findNotesMetadata(new NoteStore.NoteFilter({notebookGuid:q.book}),list.length,100,new NoteStore.NotesMetadataResultSpec({includeTitle:true,includeNotebookGuid:true,includeUpdateSequenceNum:true}))
   for(const n of (a.notes||[])){check(n.notebookGuid===q.book);list.push(meta(n))}
   if(list.length>=a.totalNotes)break
   check(a.notes?.length)
  }while(true)
  return list
 }
 check(q.id!==excluded)
 check(q.id)
 const h=await store.getNote(q.id,false,false,false,false)
 check(h.notebookGuid===q.book)
 if(q.op==='head'||h.active===false)return meta(h)
 if(q.op==='get'){
  const n=await store.getNote(q.id,true,false,false,false)
  check(n.notebookGuid===q.book)
  const links=pinned.has(q.book)?targets(n.content,await identity(),shard):undefined
  return {...meta(n),body:n.content,resources:!!n.resources?.length,links,url:classic(account,shard,n.guid)}
 }
 throw Error('unsupported operation')
}
;(async()=>{for await (const l of require('node:readline').createInterface({input:process.stdin})){
 try{console.log(JSON.stringify({ok:await action(JSON.parse(l))}))}
 catch(e){console.log(JSON.stringify({error:String(e.errorCode||e.code||e.name||'transport').slice(0,35),limit:e.rateLimitDuration||0}))}
}})()
