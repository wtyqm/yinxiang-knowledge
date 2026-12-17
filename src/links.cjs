'use strict'
// Use the classic note URI inside ENML. Do not rely on browser redirection.
const guid = /^[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}$/i
function classic(account,shard,id){
 if(!Number.isSafeInteger(account)||account<=0||!/^s[0-9]+$/.test(shard)||!guid.test(id)) throw Error('bad note identity')
 return 'evernote:///view/'+account+'/'+shard+'/'+id+'/'+id+'/'
}
function targets(body,account,shard){
 const result=[]
 for(const m of body.matchAll(/<a\b[^>]*>/gi)){
   const url=m[0].match(/\bhref\s*=\s*["']([^"']+)["']/i)?.[1]
   const id=url?.split('/')[6]
   if(!id||!guid.test(id)||url!==classic(account,shard,id))return null
   result.push(id)
 }
 return result
}
module.exports={classic,targets}
