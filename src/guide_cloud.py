"""Guarded publication, readback and explicit adoption of external edits."""
from guide_store import *
from topics import GROUPS,cloud
def cloudrow(c,k):return one(c,'select * from guide_cloud where id=?',k)
def render(c,g):
 rows=[['h','L'+str(g['level'])+' · '+g['title']],['p',g['summary']]]
 for s in json.loads(g['body']):
  rows.append(['k',s['heading']])
  rows.extend(['p',l.strip()] for l in s['body'].splitlines() if l.strip())
 refs=[]
 for r in c.execute('select distinct p.loc from guide_refs r join guide_parts p on p.id=r.part and p.m=? where r.id=? and p.kind in ("code","doc") order by p.loc',(g['m'],g['id'])):
  file,label=r[0].split('#',1)
  if file not in refs:refs.append(file)
 if refs:rows.extend([['k','代码与文档入口']]+[['p',f] for f in refs[:12]])
 if g['level']==1:
  children=list(c.execute("select title,guid from guides join guide_cloud using(id) where m=? and level=2 and guid is not null and flag='' order by title",(g['m'],)))
  if children:rows.extend([['k','关联专题']]+[['a',x,y] for x,y in children])
 return rows
def signature_rows(rows):return digest('\n'.join(x[1] for x in rows),[x[2] for x in rows if x[0]=='a'])
def valid(x,b,t):
 return x['active'] and x['book']==b and x['title']==t and not x['resources'] and x.get('links') is not None
def accept(c,k,n,rows,b):
 if not valid(n,b,rows[0][1]) or digest(plain(n['body']),n['links'])!=signature_rows(rows):return False
 with c:
  c.execute("replace into guide_cloud values(?,?,?,?,'','',?)",(k,n['id'],n['rev'],pack(rows),n.get('url','')))
  c.execute("update guides set state='published' where id=?",(k,))
  put(c,'published.body.'+k,one(c,'select body from guides where id=?',k)[0])
 return True
def guard(c,k,reason):
 with c:
  c.execute("insert into guide_cloud(id,flag) values(?,?) on conflict(id) do update set flag=excluded.flag",(k,reason))
  c.execute("update guides set state='protected' where id=?",(k,))
 return 'protected'
def send(c,w,b,notes,g):
 k=g['id'];t='L'+str(g['level'])+' · '+g['title'];cl=cloudrow(c,k);rows=render(c,g)
 if not all(safe(r[1]) for r in rows):return guard(c,k,'内容检查未通过')
 if get(c,'guide.conflict.'+k):return guard(c,k,'手改段落冲突，请核对版本')
 if cl and cl['flag']:return guard(c,k,cl['flag'])
 matches=[n for n in notes.values() if n['title']==t]
 target=notes.get(cl['guid']) if cl else None
 if cl and cl['pending']:
  if len(matches)==1 and (not cl['guid'] or matches[0]['id']==cl['guid']):
   x=w.call('get',b,id=matches[0]['id'])
   if accept(c,k,x,json.loads(cl['pending']),b):
    cl=cloudrow(c,k);target=matches[0]
    if cl['base']==pack(rows):return 'recovered'
  if cl['pending']:return guard(c,k,'待确认上次写入，禁止重复创建')
 if cl and (not target or target['title']!=t):return guard(c,k,'远端缺失或标题变化')
 if len(matches)>int(bool(target)):return guard(c,k,'远端存在同名笔记')
 if target and cl['rev']!=target['rev']:return guard(c,k,'等待更新本地镜像')
 if cl and cl['base']==pack(rows):
  if g['state']!='published':
   with c:c.execute("update guides set state='published' where id=?",(k,))
  return 'unchanged'
 with c:c.execute("insert into guide_cloud(id,pending,flag) values(?,?,'') on conflict(id) do update set pending=excluded.pending",(k,pack(rows)))
 args=dict(id=cl['guid'],rev=cl['rev']) if cl else dict(create=True)
 n=w.call('writeGuide',b,rows=rows,title=t,**args)
 if (cl and n['id']!=cl['guid']) or not accept(c,k,w.call('get',b,id=n['id']),rows,b):return guard(c,k,'回读不一致')
 return 'updated' if cl else 'created'
def publish_map(c,w,b,notes,project):
 from knowledge_map import confirm_map
 group=GROUPS[project];key='map-'+group;title='00 项目知识地图 · '+group
 if not get(c,'knowledgeMap'):return 'disabled'
 cl=cloud(c,key);n=notes.get(cl['guid']) if cl else None
 found=[z for z in notes.values() if z['title']==title]
 if get(c,key+':pending'):
  if len(found)==1 and confirm_map(c,w,b,key,found[0]['id']):return 'recovered'
  return 'protected'
 if (cl and (not n or cl['book']!=b or cl['flag'] or n['rev']!=cl['rev'] or n['title']!=title)) or len(found)>int(bool(n)):return 'protected'
 rows=[['h',group+' · 项目知识地图']]
 for r in c.execute("select * from guides join guide_cloud using(id) where project=? and state='published' and flag='' order by m,level,title",(project,)):
  rows.append(['a',r['title'],r['guid']])
  if r['level']==1:rows.append(['p',r['summary']])
 if len(rows)==1:return 'empty'
 sig=digest(rows)
 if cl and get(c,key+':signature')==sig:return 'unchanged'
 target=dict(id=cl['guid'],rev=cl['rev'],version=cl['version']) if cl else dict(create=True)
 pending=dict(book=b,id=target.get('id'),rev=target.get('rev',0),title=title,signature=sig,content=signature_rows(rows),version=target.get('version',0)+1)
 with c:put(c,key+':pending',pack(pending))
 x=w.call('writeMap',b,rows=rows,**target)
 if not confirm_map(c,w,b,key,x['id']):raise RuntimeError('地图回读失败')
 return 'updated'
def book(c,w,p,create):
 g=GROUPS[p];key='topicbook:'+g;b=get(c,key)
 w.call('identify')
 z=w.call('openTopics',group=g,expected=b,create=create)
 if not z or z==MAN or b and z!=b:raise ValueError('未绑定知识本')
 if not b:
  with c:put(c,key,z)
 return z
def publish(c,p,w=None,outcomes=None,targets=None,exclude=()):
 if not w:
  if not (cfg()['write'] and cfg()['sync']) or get(c,'verifyNoPublish')=='1' or now()<int(get(c,'cooldown',0)):raise RuntimeError('已暂停写入')
  with contextlib.closing(Wire(c)) as remote:return publish(c,p,remote,outcomes,targets,exclude)
 b=book(c,w,p,True)
 notes={n['id']:n for n in w.call('list',b)}
 from guide_intake import reserved_docs
 reserved=reserved_docs(c,p) if targets is None else set()
 stats=Counter()
 for g in c.execute('select * from guides where project=? order by level desc,title',(p,)).fetchall():
  if g['id'] in exclude or g['id'] in reserved or targets is not None and g['id'] not in targets:continue
  if not json.loads(one(c,'select settings from guide_modules where id=?',g['m'])[0])['enabled']:continue
  try:
   state=send(c,w,b,notes,g)
   stats[state]+=1
   if outcomes is not None:outcomes[g['id']]=state
  except TransportError:raise
  except Exception as e:
   stats['failed '+type(e).__name__]+=1
   if outcomes is not None:outcomes[g['id']]='failed'
  if targets is not None and outcomes.get(g['id']) not in ('created','updated','unchanged','recovered'):return dict(stats)
 if targets is not None and not targets.issubset(outcomes):return dict(stats)
 if reserved:return dict(stats)
 status=publish_map(c,w,b,notes,p)
 if targets is not None:outcomes['@map']=status
 stats['map '+status]+=1
 return dict(stats)
def adopt(c,k):
 g=one(c,'select * from guides where id=?',k);cl=cloudrow(c,k)
 if not g or not cl or not cl['guid']:raise ValueError('没有云端绑定')
 with contextlib.closing(Wire(c)) as w:
  b=book(c,w,g['project'],False)
  x=w.call('get',b,id=cl['guid'])
 if not valid(x,b,'L'+str(g['level'])+' · '+g['title']) or not safe(plain(x['body'])):raise ValueError('标题、附件或链接需人工核对')
 if x['rev']==cl['rev'] and not cl['flag'] and not get(c,'guide.conflict.'+k):return '镜像已是最新'
 if re.search(r'<(?:img|en-media|table|pre|en-todo|span|font|ul|ol|style|i|em|u|strike|code|hr)\b|\sstyle=',x['body'],re.I):raise ValueError('含复杂格式，保留云端版本，请先转换为纯文本段落')
 rows=json.loads(cl['base']);lines=plain(x['body']).splitlines()
 if len(lines)<2:raise ValueError('正文为空')
 if x['links']!=[a[2] for a in rows if a[0]=='a'] or lines[0]!=rows[0][1]:raise ValueError('链接或标题已编辑，保持保护')
 hist=one(c,'select * from guide_versions where id=? and origin=? order by v desc limit 1',k,'已发布')
 body=json.loads(get(c,'published.body.'+k,g['body']))
 headers=[s['heading'] for s in body]+[r[1] for r in rows if r[0]=='k' and r[1] in ('代码与文档入口','关联专题')]
 if any(lines.count(h)!=1 for h in headers):raise ValueError('章节标题有变，请恢复原有标题再更新')
 pos=[lines.index(h) for h in headers]+[len(lines)]
 if pos!=sorted(pos) or pos[0]<2:raise ValueError('章节顺序需核对')
 if lines[pos[len(body)]:]!=[r[1] for r in rows][next((i for i,r in enumerate(rows) if r[1] in ('代码与文档入口','关联专题')),len(rows)):]:raise ValueError('自动链接区有修改，已保护')
 for i,s in enumerate(body):
  s['body']='\n'.join(lines[pos[i]+1:pos[i+1]])
  if not s['body']:raise ValueError('章节为空')
 m=json.loads(one(c,'select settings from guide_modules where id=?',g['m'])[0])
 a={r['id']:dict(r) for r in c.execute('select * from guide_parts where m=?',(g['m'],))}
 with c:
  saveguide(c,m,k,g['level'],g['title'],g['terms'],g['goal'],' '.join(lines[1:pos[0]]),body,a,'人工')
  c.execute("update guides set state='published' where id=?",(k,))
  c.execute("update guide_cloud set flag='',rev=?,base=?,pending='' where id=?",(x['rev'],pack(render(c,one(c,'select * from guides where id=?',k))),k))
  prior_manual={s['key'] for s in json.loads(get(c,'guide.manual.'+k,'[]'))}
  before={s['key']:s for s in json.loads(get(c,'published.body.'+k,'[]'))}
  put(c,'guide.manual.'+k,pack([s for s in body if before.get(s['key'])!=s or s['key'] in prior_manual]))
  put(c,'guide.conflict.'+k,'')
  put(c,'published.body.'+k,pack(body))
  c.execute("update guide_modules set signature='' where id=?",(g['m'],))
  put(c,'review.'+k,'1')
 return '已更新本地镜像，旧版本已保留'
