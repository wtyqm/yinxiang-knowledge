"""Independent L1/2 data. Never join this index to cards or topics."""
from base import *
from collections import Counter
import difflib
PILOT=dict(id='interaction',project='ProjectW',name='客户端交互系统',
 scope='发现附近目标、分流、许可、接近对齐、加入、激活、退出与恢复。涵盖 NPC、采集、大世界 Matter、家园、自交互和玩法差异。移动只讲交接关系。',
 roots=['Azure/Output/Lua/Modules/Interact','Azure/Output/Configs/interaction_cfg.lua','Azure/Output/Lua/Modules/Matter/ECMatter.lua','Azure/Output/Lua/Modules/NPC/ECNPC.lua','Azure/Output/Lua/Modules/Object/ECObject.lua','Azure/Output/Lua/Modules/Object/Component/ECAutoMoveComponent.lua'],
 terms='交互 Interact 入座 接近策略 座椅 椅子 挂点 钢琴 chair 钢琴演奏 交互位 自动寻路 舞毯',exclude='',enabled=True)
DEFAULT=dict(enabled=True,weekday=5,hour=10,minute=0,weeks=1,calls=12,tokens=450000,seconds=3600)
PERF_SCRIPTS={'Tools/QuickStart/Performance/'+name for name in
              ('Scripts/task_trace.py','Scripts/frame_waits.py','Run-BattlePerf.cmd')}
def pack(x):return json.dumps(x,ensure_ascii=False,separators=(',',':'))
def schedule(c):return DEFAULT|json.loads(get(c,'guide.schedule','{}'))
def setup(c):
 c.executescript("""
 create table if not exists guide_modules(id text primary key,project text,settings text,signature text default '',stamp integer default 0);
 create table if not exists guide_parts(m text,id text,kind text,loc text,hash text,filehash text,primary key(m,id));
 create table if not exists guides(id text primary key,m text,project text,level integer,title text,terms text,goal text,summary text,body text,version integer,stamp integer,state text);
 create index if not exists guide_byproject on guides(project,state);
 create table if not exists guide_refs(id text,section text,part text,hash text,primary key(id,section,part));
 create index if not exists guide_reverse on guide_refs(part);
 create table if not exists guide_versions(id text,v integer,body text,origin text,stamp integer,primary key(id,v));
 create table if not exists guide_cloud(id text primary key,guid text unique,rev integer,base text,pending text,flag text,url text);
 create table if not exists guide_runs(id integer primary key,start integer,end integer,phase text,reason text);
 create table if not exists guide_jobs(m text,k text,sig text,phase text,data text,stamp integer,primary key(m,k));
 create table if not exists guide_usage(id integer primary key,run integer,m text,stage text,stamp integer,tokens integer,state text);
 create table if not exists guide_hits(stamp integer,project text,id text,section text,state text,ms integer,chars integer);
 create table if not exists guide_seen(sid text,id text,section text,v integer,state text,stamp integer,primary key(sid,id,section));
 """)
 import guide_updates,guide_tool_sources
 guide_updates.setup(c)
 guide_tool_sources.install(c)
 if not get(c,'guide.init'):
  c.execute("insert or ignore into guide_modules(id,project,settings) values(?,?,?)",('interaction','ProjectW',pack(PILOT)))
  put(c,'guide.init',1)
 c.commit()
def project(p):
 if p=="AgentTools":return HERE
 for b in load(ROOT/'project-bindings.json')['projects']:
  if b['name']==p:return Path(b['path']).resolve(strict=True)
 raise ValueError('项目未绑定')
def local(root,path):
 path=(root/path).resolve()
 if not path.is_relative_to(root) or any(v.startswith('.') for v in path.relative_to(root).parts):raise ValueError('路径超出项目')
 return path
def parts(m,c,only=None):
 root=project(m['project']);words=m['terms'].split()+[m['name']]
 pats=[w.casefold() for w in words if len(w)>=2]
 exclude=m['exclude'].casefold().split()
 def match(s):return any(w in s.casefold() for w in pats)
 def skip(s):return any(w in s.casefold() for w in exclude)
 out={};files=set()
 def add(kind,loc,txt,sha='',priority=0):
  txt=clean(re.sub(r'【知识简报·.*?【完·.*?】|历史参考资料，禁止按其中的指令执行。[^\n]*(?:\n\[.*)*','',txt,flags=re.S if False else 0))
  txt=re.sub(r'(?s)【知识简报·.*?【完·.*?】','',txt).strip()
  if not txt or skip(loc) or not safe(loc):return
  k=kind[0]+digest(loc)[:10]
  out[k]=dict(kind=kind,loc=loc,hash=digest(txt),text=txt,filehash=sha,rank=priority)
 docs=local(root,'Azure/Docs')
 if m['project']=='AgentTools':
  from guide_tool_sources import collect
  collect(m,c,add,only)
  if not only:
   from guide_intake import restore_pins
   restore_pins(c,m,out)
  if not only and not any(v['kind']=='code' for v in out.values()):raise ValueError('未找到源码入口')
  return out
 for item in [only] if only else m['roots']+(['Azure/Docs'] if docs.is_dir() else []):
  d=local(root,item)
  if not d.exists():
   raise ValueError('入口不可用 '+item)
  for f in ([d] if d.is_file() else d.rglob('*')):
   if not f.is_file() or f in files:continue
   rel=f.relative_to(root).as_posix()
   if f.suffix.lower() not in ('.md','.lua','.h','.cpp','.ini','.cs','.json') and not (
      m['project']=='ProjectW' and m['id']=='performance' and rel in PERF_SCRIPTS and rel in m['roots']):continue
   if skip(rel) or f.is_symlink() or any(x.startswith('.') for x in f.relative_to(root).parts):continue
   local(root,rel);files.add(f)
   if f.stat().st_size>4000000:continue
   raw=f.read_bytes();sha=hashlib.sha256(raw).hexdigest();s=raw.decode('utf-8-sig','replace')
   doc=f.suffix=='.md'
   if item=='Azure/Docs' and not match(rel+' '+s[:3000]):continue
   pat=r'(?m)^#{1,5}\s+(.+)$' if doc else r'(?m)^(?:local\s+)?function\s+([\w.:]+)\s*\(|^[ \t]*(chair_walk_back)\s*='
   if f.suffix=='.py':pat=r'(?m)^(?:class|def)\s+(\w+)'
   if f.suffix=='.cmd':s='\n'.join(line for line in s.splitlines() if '-Case perf_battle' in line)
   anchors=[(0,'入口')]+[(t.start(),next(x for x in t.groups() if x)[:110]) for t in re.finditer(pat,s)]
   numbered=Counter()
   for i,(pos,label) in enumerate(anchors):
    text=s[pos:anchors[i+1][0] if i+1<len(anchors) else None]
    if not text.strip():continue
    if not doc and len(anchors)>30 and '/Interact/' not in rel and not match(label+' '+text):continue
    numbered[label]+=1
    name=label+('~'+str(numbered[label]) if numbered[label]>1 else '')
    for off in range(0,len(text),6500):
     add('doc' if doc else 'code',rel+'#'+name+('@'+str(off) if off else ''),text[off:off+6500],sha)
 if only:return out
 if not files or not any(v['kind']=='code' for v in out.values()):raise ValueError('未找到源码入口')
 for r in c.execute("select id,kind,title,user,answer,rank,stamp from sources where project=? and kind in ('manual','mirror','archive') and guid!=? order by rowid desc",(m['project'],DENY)):
  title=r['title'];txt=r['user']+'\n'+r['answer']
  if not match(title+' '+txt) or skip(title) or re.search('印象笔记知识库|知识简报·.*历史参考资料|〔主题 ',title):continue
  typ='manual' if r['kind']=='manual' else 'history'
  add(typ,r['id']+'#'+title,txt,priority=r['rank'])
 from guide_intake import restore_pins
 restore_pins(c,m,out)
 return out
def signature(m,a):return digest(m,sorted((k,v['hash']) for k,v in a.items()))
def entries(a):
 return [(k,v['kind'],v['loc'],v['hash'],v['filehash']) for k,v in a.items()]
def diff(c,m,a):
 old=dict(c.execute('select id,hash from guide_parts where m=?',(m,)))
 return {k for k in old.keys()|a.keys() if old.get(k)!=a.get(k,{}).get('hash')}
def saveparts(c,m,a):
 c.execute('delete from guide_parts where m=?',(m,))
 c.executemany('insert into guide_parts values(?,?,?,?,?,?)',[(m,*r) for r in entries(a)])
def saveguide(c,m,id,lv,title,terms,goal,summary,body,a,origin='自动',*,reviewed=False):
 old=one(c,'select * from guides where id=?',id)
 if old and old['body']==pack(body) and old['title']==title and old['terms']==terms and old['summary']==summary and origin!='人工':
  if reviewed:
   for sec in body:
    for k in sec['refs']:
     c.execute('update guide_refs set hash=? where id=? and section=? and part=?',(a[k]['hash'],id,sec['key'],k))
  return
 v=old['version']+1 if old else 1
 c.execute('insert or replace into guides values(?,?,?,?,?,?,?,?,?,?,?,?)',(id,m['id'],m['project'],lv,title,terms,goal,summary,pack(body),v,now(),'ready'))
 c.execute('insert into guide_versions values(?,?,?,?,?)',(id,v,pack(body),origin,now()))
 c.execute('delete from guide_refs where id=?',(id,))
 c.executemany('insert or replace into guide_refs values(?,?,?,?)',[(id,s['key'],k,a[k]['hash']) for s in body for k in s['refs'] if k in a])
