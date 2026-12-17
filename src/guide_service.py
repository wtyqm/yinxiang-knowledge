from guide_store import *
import secrets
import guide_updates as updates
import guide_maintenance as mt
import msvcrt
@contextlib.contextmanager
def exclusive():
 with (DATA/'guides.lock').open('a+b') as f:
  f.seek(0)
  try:msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
  except OSError:raise RuntimeError('已有任务正在运行')
  yield
def next_time(s,stamp):
 dt=datetime.datetime.fromtimestamp(stamp)
 goal=dt.replace(hour=s['hour'],minute=s['minute'],second=0,microsecond=0)
 if s.get('workdays'):
  if goal<=dt:goal+=datetime.timedelta(days=1)
  while goal.weekday()>=5:goal+=datetime.timedelta(days=1)
 else:
  goal+=datetime.timedelta(days=(s['weekday']-dt.weekday())%7)
  if goal<=dt:goal+=datetime.timedelta(days=7)
 return int(goal.timestamp())
def planned_time(c,s):
 n=int(get(c,'guide.next',0))
 if not n or not s.get('workdays'):return n
 # Coalesce missed dates into the next weekday slot, never start a stale Friday run on Saturday.
 today=datetime.datetime.fromtimestamp(now()).replace(hour=0,minute=0,second=0,microsecond=0)
 return max(n,next_time(s,int(today.timestamp())-1))
def due(c):
 s=schedule(c)
 return s['enabled'] and 0<planned_time(c,s)<=now() and now()>=int(get(c,'guide.retry',0))
def launch_due(c):
 from guide_intake import queued
 if rid:=queued(c):spawn('intake',rid);return
 if not get(c,'guide.init') or not schedule(c)['enabled']:return
 if due(c):spawn('due')
 else:
  pending=next_resume(c)
  if pending:spawn('resume',pending)
  elif not (DATA/'pause-refresh').exists() and one(c,"select 1 from meta where k glob 'guide.publishcheck.*'"):spawn('refresh')

def next_resume(c):
 if not schedule(c)['enabled'] or now()<int(get(c,'cooldown',0)):return
 for row in c.execute("select id,settings from guide_modules order by id"):
  wait=json.loads(get(c,'guide.resume.'+row['id'],'{}'))
  if 0<wait.get('at',0)<=now() and json.loads(row['settings'])['enabled']:return row['id']

def retry_time(c,e):
 # Ambiguous model billing, protected edits and validation failures require attention.
 if isinstance(e,TransportError):
  delay=int(e.args[1] or 0) if len(e.args)>1 else 0
  if delay:return now()+delay+60
  if str(e.args[0]).upper() in ('ECONNRESET','ETIMEDOUT','EAI_AGAIN','ENETUNREACH','ECONNREFUSED','ENOTFOUND'):return now()+600
 if isinstance(e,RuntimeError):
  if str(e)=='模型调用 network':return now()+600
  if str(e)=='模型调用 limited':return now()+3600
  if str(e).startswith(('今日调用次数','今日剩余')):
   return int(datetime.datetime.combine(datetime.date.today()+datetime.timedelta(days=1),datetime.time.min).timestamp())+60
  if str(e).startswith(('定时批次调用','定时批次剩余','定时批次已达')):return now()+3600
 return 0
def spawn(action,arg=''):
 subprocess.Popen([Path(sys.executable).with_name('python.exe'),'-I','-B','-X','utf8','-c','import sys,runpy;sys.path.insert(0,sys.argv.pop(1));runpy.run_module("guide_service",run_name="__main__")',str(HERE),action,arg],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=0x08000000,cwd=HERE)
def run(c,action,arg=''):
 if action=='refresh':
  from guide_refresh import process
  with exclusive():
   if schedule(c)['enabled'] and not (DATA/'pause-refresh').exists():return process(c)
  return
 if action=='intake':
  from guide_intake import worker
  return worker(c,arg)
 from guide_build import build
 from guide_cloud import publish,adopt
 with exclusive():
  if action=='due' and not due(c):return
  if action=='resume' and (not arg or arg!=next_resume(c)):return
  mt.migrate(c)
  only=''
  if action=='retry':
   target=next((x for x in mt.current(c) if x['doc']==arg),None)
   if not target:return
   only=arg if not arg.endswith('.@module') else ''
   arg=target['m']
  slot=str(get(c,'guide.next')) if action=='due' else (json.loads(get(c,'guide.resume.'+arg,'{}')).get('slot','') if action=='resume' else '')
  with c:
   c.execute("update guide_runs set phase='中断',end=? where end is null",(now(),))
   run=c.execute("insert into guide_runs(start,phase,reason) values(?,'运行中',?)",(now(),action)).lastrowid
   tag={'due':'定时更新','run':'手动更新','retry':'手动重试','resume':'定时续跑','mirror':'更新镜像'}[action]
   put(c,'guide.info.'+str(run),pack(dict(type=tag,slot=slot)))
  details=[];ok=True;retries={};attempts={};needs_human=False
  try:
   if action=='mirror':details.append(adopt(c,arg))
   else:
    modules=[json.loads(x[0]) for x in c.execute("select settings from guide_modules where (?='' or id=?)",(arg,arg))]
    projects={}
    skip=set()
    for m in modules:
     if not m['enabled']:continue
     mid=m['id']
     key='guide.resume.'+mid
     attempts[mid]=json.loads(get(c,key,'{}')).get('count',0) if action=='resume' else 0
     if action in ('due','resume') and get(c,key):
      with c:c.execute('delete from meta where k=?',(key,))
     trace=updates.Batch(c,run,m)
     trace.slot=slot;trace.only=only
     trace.data.update(type=tag,slot=slot)
     try:
      build(c,run,m,manual=(action in ('run','retry')),trace=trace)
      failed=[z for z in trace.data['docs'] if z.get('error')]
      skip.update(z['id'] for z in failed)
      if failed:
       ok=False;needs_human=True
       for z in failed:details.append(z['id']+' '+z['error'][:90])
      details.append(m['name']+' '+trace.summary())
      projects.setdefault(m['project'],[]).append(mid)
     except Exception as e:
      c.rollback();trace.fail(message(e));ok=False;details.append(m['name']+' '+message(e))
      skip.update(z[0] for z in c.execute('select id from guides where m=?',(mid,)))
      when=retry_time(c,e)
      with c:mt.track(c,mid,only or mid+'.@module',run,message(e),'等待执行' if when else '自动重试')
      if when:retries[mid]=when
      else:needs_human=True
    for p in sorted(projects):
     outcomes={}
     excluded=skip|{i['doc'] for i in mt.records(c,mt.QUEUE)}
     excluded.update(x['doc'] for x in mt.pending(c).values() if x['kind']!='待发布确认' and x['run']==run)
     active_docs={z['id'] for rec in c.execute('select data from guide_updates where run=? and project=?',(run,p)) for z in json.loads(rec[0])['docs']}
     excluded.update(x['doc'] for x in mt.pending(c).values() if x['doc'] not in active_docs)
     if only:excluded.update(z[0] for z in c.execute('select id from guides where project=? and id<>?',(p,only)))
     try:result=publish(c,p,outcomes=outcomes,exclude=excluded)
     except Exception as e:
      updates.cloud_status(c,run,p,'失败或待确认 '+message(e),outcomes)
      when=retry_time(c,e)
      if when:
       for mid in projects[p]:retries[mid]=when
      else:needs_human=True
      if isinstance(e,TransportError) and len(e.args)>1 and e.args[1]:
       with c:put(c,'cooldown',when)
      ok=False;details.append(p+' '+message(e))
      continue
     updates.cloud_status(c,run,p,result,outcomes)
     details.append(p+' '+pack(result))
     if any(x.get('kind')=='待发布确认' and x['run']==run for x in mt.pending(c).values()):ok=False;needs_human=True
     if any(x.startswith('failed') or 'protected' in x for x in result):ok=False;needs_human=True
  except Exception as e:
   c.rollback();ok=False;details.append(message(e))
   if isinstance(e,TransportError) and len(e.args)>1 and e.args[1]:
    with c:put(c,'cooldown',now()+int(e.args[1])+60)
  with c:
   c.execute('delete from guide_seen where stamp<?',(now()-90*86400,))
   c.execute('delete from guide_hits where stamp<?',(now()-90*86400,))
   # Retry only unfinished modules. The next regular deadline stays intact.
   for mid,when in retries.items():
    count=attempts[mid]+1
    if count<=2 and schedule(c)['enabled'] and action in ('due','resume'):
     put(c,'guide.resume.'+mid,pack(dict(at=when,count=count,slot=slot)))
     details.append(mid+' 等待自动重试 '+datetime.datetime.fromtimestamp(when).strftime('%m/%d %H:%M'))
    else:details.append(mid+' 将在下次定时更新继续')
   if action=='due':
    s=schedule(c);n=int(get(c,'guide.next',0))
    if s.get('workdays'):n=next_time(s,now())
    elif n<=now():n+=604800*s['weeks']*(1+(now()-n)//(604800*s['weeks']))
    put(c,'guide.next',n)
    put(c,'guide.retry',0)
   records_=[json.loads(x[0]) for x in c.execute('select data from guide_updates where run=?',(run,))]
   phase=mt.classify(c,run,'完成' if ok else '需处理',records_)
   c.execute("update guide_runs set end=?,phase=?,reason=? where id=?",(now(),phase,' · '.join(details),run))
 return details
def message(e):
 return brief(str(e),160) if isinstance(e,(ValueError,RuntimeError)) else type(e).__name__
def validate(c,x):
 p=x['project'];root=project(p);k=x.get('id') or digest(p,x['name'])[:14]
 prev=one(c,'select project from guide_modules where id=?',k)
 if prev and prev[0]!=p:raise ValueError('不能更换项目')
 if p=='AgentTools':
  from guide_tool_sources import MODULE
  if k!=MODULE['id']:raise ValueError('首期仅支持印象笔记知识库')
  return dict(MODULE,enabled=bool(x['enabled']))
 if p not in ('ProjectW','IClient') or not re.fullmatch('[a-z0-9_-]{1,36}',k):raise ValueError('项目或模块无效')
 m={z:x[z].strip() for z in ('name','scope','terms','exclude')}
 if not m['name'] or len(m['name'])>64 or not m['scope'] or not safe(' '.join(m.values())):raise ValueError('请核对名称和职责')
 if not m['terms']:m['terms']=m['name'].removesuffix('系统')
 paths=x['roots']
 if not paths:
  folders=[local(root,n) for n in ['Azure/Output/Lua/Modules','Azure/Source','Source','Scripts']]
  paths=[d.relative_to(root).as_posix() for f in folders if f.is_dir() for d in f.iterdir() if d.is_dir() and any(w.lower() in d.name.lower() for w in m['terms'].split())][:10]
  if not paths:
   for f in folders:
    if not f.is_dir():continue
    counts=Counter()
    for file in f.rglob('*.lua'):
     local(root,file.relative_to(root))
     if file.is_symlink() or file.stat().st_size>500000:continue
     if any(w in file.read_text('utf8',errors='ignore') for w in m['terms'].split() if len(w)>=2):counts[file.relative_to(f).parts[0]]+=1
    if counts:paths=[(f/k).relative_to(root).as_posix() for k,_ in counts.most_common(2)];break
 if not paths:raise ValueError('无法定位入口，请填写源码路径或别名')
 for r in paths:
  if '..' in Path(r).parts or ':' in r or any(a.lower() in ['node_modules','saved','intermediate'] for a in Path(r).parts):raise ValueError('路径不可用')
  if not r or not r.strip('./\\') or Path(r).is_absolute() or not local(root,r).exists():raise ValueError('入口无效')
 return dict(m,id=k,project=p,roots=paths,enabled=bool(x['enabled']))
def catalog_search(c,query,full=True,project='',module=''):
    """Limit the directory first. No automatic hits, history, or query logging."""
    from knowledge_terms import lexicon,analyse,snippet
    if not isinstance(query,str) or len(query)>256:raise ValueError('请输入不超过 256 个字符的关键词')
    if not isinstance(full,bool) or not isinstance(project,str) or not isinstance(module,str):
        raise ValueError('搜索范围无效')
    q=query.strip()
    if not q:return dict(items=[])
    cache={};items=[];queries={};overviews={};direct=set()
    sql="""select g.id,g.project,g.m,g.level,g.title,g.summary,g.version,coalesce(json_extract(m.settings,'$.name'),g.m) module,
            g.body body from guides g left join guide_modules m on g.m=m.id and m.project=g.project
            where (?='' or g.project=?) and (?='' or g.m=?) order by g.project,g.m,g.level,g.title"""
    for row in c.execute(sql,(project,project,module,module)):
        p=row['project']
        if p not in queries:queries[p]=analyse(q,lexicon(c,p))
        query=queries[p]
        fields=[row[k] or '' for k in ('title','module','summary')]
        # Match locally before doing any file I/O. Never return unverified snippets.
        if not any(map(query.tier,fields)) and not (full and any(query.tier(s['heading']+'\n'+s['body']) for s in json.loads(row['body']))):continue
        sections=mt.verify_web(c,row,cache)
        held=any(s.get('check') for s in sections)
        if held:fields[2]=''
        tier=max(map(query.tier,fields))
        fragment=''
        weight=next((w for t,w in zip(fields,(4,3,2)) if tier and query.tier(t)==tier),0)
        if full:
            for section in sections:
                if section.get('check'):continue
                text=(section.get('heading') or '')+chr(10)+(section.get('body') or '')
                rank=query.tier(text)
                if rank>tier or (rank==tier and rank and not fragment):
                    if rank>tier:weight=1
                    tier=rank
                    fragment=snippet(text,query,tier)
                    if tier==2:break
        if tier:
            item=dict(id=row['id'],summary=fields[2] or '部分章节待核实',snippet=fragment,marks=[q] if tier==2 else query.keys,
                      score=tier*10+weight)
            group=(p,row['m'])
            if row['level']==1 and weight==2 and not fragment:
                overviews[row['id']]=group
            if row['level']==2 and weight==4:
                direct.add(group)
            items.append(item)
    # Summary-only scattered mentions are weak evidence if directly titled
    # results exist in this scope. Preserve literal and section matches.
    # Prefer a focused topic to a directory overview that merely repeats
    # its name. Keep literal title matches and independent modules intact.
    items=[x for x in items if overviews.get(x['id']) not in direct]
    if any(x['score']%10==4 for x in items):
        items=[x for x in items if x['score']!=12 or x['snippet']]
    return dict(items=sorted(items,key=lambda r:-r['score']))

def api(c,x):
 if x.get('action','').startswith('intake_'):
  from guide_intake import api as intake
  return intake(c,x)
 if x.get("action")=="catalog_search":return catalog_search(c,x.get('q'),x.get('full',True),x.get('project',''),x.get('module',''))
 act=x['action'];k=x.get('id','')
 if act in ('ignore','retry','toggle_debug'):
  with exclusive(),c:
   if act=='toggle_debug':
    put(c,'guide.debug','0' if get(c,'guide.debug','1')=='1' else '1')
    return dict(msg='已更新调试设置')
   issue=next((z for z in mt.current(c) if z['doc']==k),None)
   if not issue or issue['run']!=x.get('run'):raise ValueError('问题已发生变化，请刷新')
   if act=='retry':
    settings=one(c,'select settings from guide_modules where id=?',issue['m'])
    if not settings or not json.loads(settings[0])['enabled']:raise ValueError('模块已暂停，暂时无法重试')
   if act=='ignore':
    current=mt.pending(c).get(k)
    if not current:raise ValueError('待核实项将随模块更新处理')
    current['ignored']=True
    put(c,mt.PREFIX+k,pack(current))
    return dict(msg='已关闭本批提醒，下个定时批次继续尝试')
  spawn('retry',k)
  return dict(msg='已提交重试')
 if act=='summaries':
  ids=x.get('ids')
  if not isinstance(ids,list) or len(ids)>16 or not all(isinstance(key,str) and len(key)<=150 for key in ids):raise ValueError('文章列表无效')
  cache={};items={}
  for key in ids:
   row=one(c,'select * from guides where id=?',key)
   if row:
    held=any(mt.check(c,row,z,cache) for z in json.loads(row['body']))
    items[key]='部分章节待核实' if held else row['summary']
  return dict(items=items)
 if act=='updates':
  items=[json.loads(r[0]) for r in c.execute('select data from guide_updates where run=? order by m',(int(k),))]
  for item in items:
   if item.get('mid'):
    item['usage']=[dict(row) for row in c.execute('select stage,tokens,state from guide_usage where run=? and m=? order by id',(int(k),item['mid']))]
   for d in item['docs']:d['status']=mt.outcome(d)
  return dict(items=items)
 if act=='list':
  # Metadata only; opening the task list must not walk source files.
  s=schedule(c);o=cfg()
  return dict(issues=mt.current(c),debug=get(c,'guide.debug','1')=='1',schedule=s,due=planned_time(c,s),dailyTokens=o['tokens'],dailyCalls=o['daily'],
   modules=[json.loads(z[0])|dict(stamp=z[1]) for z in c.execute('select settings,stamp from guide_modules')],
   docs=[dict(z) for z in c.execute("select g.id,g.m,g.project,g.level,g.title,'' summary,g.version,g.stamp,g.state,c.flag,c.url from guides g left join guide_cloud c using(id) order by g.m,g.level,g.title")],
   runs=mt.run_rows(c),
   jobs=[dict(z) for z in c.execute("select m,k,phase,stamp from guide_jobs order by stamp desc limit 32")],
   hits=[dict(z) for z in c.execute('select * from guide_hits order by rowid desc limit 60')])
 if act=='detail':
  g=dict(one(c,'select * from guides where id=?',k))
  g['body']=mt.verify_web(c,g,{})
  if any(z.get('check') for z in g['body']):g['summary']='部分章节待核实'
  g['conflict']=json.loads(get(c,'guide.conflict.'+k) or '[]')
  g['refs']=[dict(z) for z in c.execute("select section,kind,loc from guide_refs r join guide_parts p on p.id=r.part where m=? and r.id=? order by section,kind",(g['m'],k))]
  g['versions']=[dict(z) for z in c.execute("select v,stamp,origin from guide_versions where id=? order by v desc limit 50",(k,))]
  return g
 if act=='diff':
  rows=c.execute("select body from guide_versions where id=? and v<=? order by v desc limit 2",(k,int(x['v']))).fetchall()
  a=[[s['heading']+'\n'+s['body'] for s in json.loads(row[0])] for row in rows]
  return dict(text='\n'.join(difflib.unified_diff((a+[[]])[1],a[0],lineterm='')))
 if act=='preview':
  m=validate(c,x);a=parts(m,c)
  return dict(roots=m['roots'],counts=dict(Counter(r['kind'] for r in a.values())),files=sorted(set(r['loc'].split('#')[0] for r in a.values() if r['kind'] in ('doc','code')))[:70])
 if act in ('run','mirror'):
  if act=='mirror' and not k:raise ValueError('请指定笔记')
  if k and not re.fullmatch('[a-zA-Z0-9_.-]{1,110}',k):raise ValueError()
  with exclusive():pass
  spawn(act,k);return dict(msg='任务已提交，请在更新任务中查看进度')
 with exclusive(),c:
  if act=='module':
   m=validate(c,x)
   c.execute("insert into guide_modules(id,project,settings) values(?,?,?) on conflict(id) do update set settings=excluded.settings",(m['id'],m['project'],pack(m)))
  elif act=='schedule':
   s={key:int(x[key]) for key in DEFAULT};s['enabled']=bool(x['enabled'])
   mode=x.get('workdays',schedule(c).get('workdays',False))
   if mode not in (True,False,'1','0'):raise ValueError('周期无效')
   s['workdays']=bool(int(mode))
   for key,lo,hi in [('weekday',0,6),('hour',0,23),('minute',0,59),('weeks',1,52),('calls',1,500),('tokens',30000,10000000),('seconds',60,86400)]:
    if not lo<=s[key]<=hi:raise ValueError('超出允许范围')
   put(c,'guide.schedule',pack(s));put(c,'guide.next',next_time(s,now()));put(c,'guide.retry',0)
  else:raise ValueError('未知操作')
 return dict(msg='已保存')
if __name__=='__main__':
 with contextlib.closing(connect()) as c:run(c,*sys.argv[1:])
