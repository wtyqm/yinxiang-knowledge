"""Local routing. Original partitions are immutable. Tool fragments have no cloud link."""
from base import *
from collections import Counter
TOOL='Other/69297a1125397b87'
TARGETS=('ProjectW','IClient',TOOL)
tag=re.compile(r'印象笔记|知识库|知识调试|知识面板|内部编号|调试中心|会话备份|知识提炼|工作流|(?:企业微信|企微).{0,9}(?:桥接|codex)|wecom.codex|codex.{0,24}(?:插件|工具|自动|任务|会话|技能|配置|环境|桥接|脚本|助手|agent|hook|skill|mcp)|(?:skill|技能|插件|脚本|工具).{0,10}(?:开发|解析|改造|优化|生成|安装|实现|配置)|(?:开发|升级|修复|创建|编写|更新|修改|新建|完善|制作).{0,18}(?:技能|脚本|插件|skill|自动化工具|codex)|自动化(?:任务|脚本|工具)|SKILL\.md|codex-cli|MCP 服务',re.I)
biz=re.compile(r'project.?w|w[_ ]?(?:项目|client)|iclient|azure|业务|lua|\.cpp|npc|角色|玩家|战斗|蓝图|回拉|镜头|关卡|动画|(?:[a-z]:[\\/])|https?://|[\\/][\w.-]+[\\/]|[a-z]{2,}_[a-z]+|[a-f0-9]{12,}',re.I)
specific=re.compile(r'知识库|印象笔记|内部编号|codex(?![\\-]clipboard)|wecom|企微桥接|企业微信.{0,8}桥接|\bskill\b|技能(?:脚本|开发|解析|改造|优化|编写|安装)|日志分析技能|mcp 服务|自动化任务',re.I)
using=re.compile('(?:使用|利用|用现成|调用).{0,20}(技能|脚本|工具|skill).{0,12}(查看|查找|排查|分析|运行)',re.I)
dev=re.compile('修复|新增|开发|创建|改造|修改|升级|完善|编写|优化|调试|构建|搭建|设计|实现|配置|自动化|改进|测试|调研|接入|安装')
def setup(c):
    c.executescript("""
    create index if not exists capture_turn on sources(sid,tid);
    create table if not exists capture_origin(id text primary key, parent text, hash text, prior text, priorhash text);
    create index if not exists origin_parent on capture_origin(parent);
    create table if not exists capture_class(id text primary key,hash text,lane text);
    create table if not exists capture_batches(id text primary key,mode text,day text,started int,attempts int,input int,output int,status text,items text,limits text);
    create table if not exists capture_review(id text,stamp int,project text,version text,action text,title text,primary key(id,version));
    create trigger if not exists remove_capture after delete on sources begin
      delete from jobs where id in (select id from capture_origin where parent=old.id or prior=old.id);
      delete from sources where id in (select id from capture_origin where parent=old.id or prior=old.id);
      delete from capture_origin where parent=old.id or prior=old.id or id=old.id;
    end;
    """)
    if not get(c,'captureCut'):
        put(c,'captureCut',int(time.time()*1000))
        c.execute("insert or ignore into capture_class select id,hash,'history' from sources")
    c.commit()

def tool_query(t):
    return tag.search(t) and not (using.search(t) and not dev.search(t))

def split(s):
    # Emit only self-contained, non-business statements to the shared destination.
    def filter_text(txt):
        return '\n'.join(z.strip() for z in re.split('(?<=[。！；])|\n',txt) if tag.search(z) and specific.search(z) and not biz.search(z) and not using.search(z) and safe(z) and len(z)<600)
    p=s['project'];u=s['user'];a=s['answer']
    title=s['title']
    choice=bool(re.fullmatch(r'> [^\n]{5,120}[？?]\n+[^>\n]{3,80}',u))
    if not tool_query(u) and not (tool_query(title) and (choice or dev.search(title))) and not (tag.search(a) and dev.search(a)):return
    if not specific.search(u+'\n'+title+'\n'+a):return
    if p in ('ProjectW','IClient') or biz.search(u+'\n'+a):
        x,y=filter_text(u),filter_text(a)
        if choice and tag.search(u) and not biz.search(u):x=u
        if not x and not y:return
        if not dev.search(x+y) and not choice and not re.search('知识库|印象笔记|工作流|桥接',x):return
        return x,y
    return u,a

def lane(c,s):
    r=one(c,'select lane from capture_class where id=?',s['id'])
    if r:return r[0]
    t=s['tid'][:13].replace('-','')
    return 'daily' if re.fullmatch('[a-f0-9]{12}',t) and int(t,16)>=int(get(c,'captureCut',0)) else 'history'

def route(c,s,write=False):
    p=s['project']; k=s['id']; h=s['hash']; items=[]
    cls=lane(c,s)
    if s['guid']==DENY:return []
    if write:c.execute('replace into capture_class values(?,?,?)',(k,h,cls))
    frag=split(s) if p!=TOOL and s['kind']!='manual' else None
    if p in TARGETS and s['answer'] and (s['rank'] or (s['user'] and len(s['answer'])>=85 and not re.search(r'(?i)^(?:/compact|/status|查看印象笔记绑定)',s['user']))):
        items.append((k,p))
    if frag:
        u,a=frag
        key=digest('tool',k)[:24]
        title='知识库与面板' if re.search('知识库|知识面板|内部编号|印象笔记',s['title']+u) else 'Codex 工具与工作流'
        fp=digest(TOOL,title,u,a)
        items.append((key,TOOL))
        if write:
            prev=one(c,"select * from sources where sid=? and tid<? and kind='mirror' and tid not like '%/plan/%' order by tid desc limit 1",s['sid'],s['tid']) if u.startswith('> ') else None
            old=one(c,'select hash from sources where id=?',key)
            if old and old[0]!=fp:
                from indexer import drop
                drop(c,[key])
            c.execute('insert or ignore into sources values(?,?,?,?,?,?,?,?,?,?,?,?,?)',(key,TOOL,'fragment','','local-'+key,s['sid'],s['tid'],title,u,a,fp,s['stamp'],s['rank'] or 40))
            c.execute('replace into capture_origin values(?,?,?,?,?)',(key,k,h,prev['id'] if prev else '',prev['hash'] if prev else ''))
            c.execute('replace into capture_class values(?,?,?)',(key,fp,cls))
    if write:
        for key,_ in items:
            c.execute("insert or ignore into jobs(id,hash,state) select id,hash,'ready' from sources where id=?",(key,))
    return items

def confirmed(c,s):
    m=re.fullmatch(r'> ([^\n]{5,120}[？?])\n+([^>\n]{3,80})',s['user'])
    if not m:return
    q,v=m.groups()
    if re.search('是否按照|接下来|开始实施|如何推进|本次.*试跑|同意，|立即执行',q+v):return
    prev=one(c,"select * from sources where sid=? and tid<? and kind='mirror' and tid not like '%/plan/%' order by tid desc limit 1",s['sid'],s['tid'])
    if prev and q in prev['answer'] and '**'+v+'**' in prev['answer'] and ':::question_for_user' in prev['answer']:
        return q,v,prev

def record(c,s,x):
    from worker import ingest
    from topics import store_topic,topic
    decision=confirmed(c,s)
    if decision:
        q,v,prev=decision
        x=dict(source=s['id'],type='decision',role='user',quote=s['user'],title=q,claim=q+' '+v,status='candidate',scope='仅原项目')
    if s['kind']=='fragment' and biz.search(' '.join(str(v) for k,v in x.items() if k not in ('source','related','connections','topic'))):return 'review_scope'
    import diagnostics as dg
    dg.last_card=None
    result=ingest(c,x,s['hash'])
    if result!='done' or not dg.last_card:return result
    key=dg.last_card[0];card=one(c,'select * from cards where id=?',key)
    if decision and card['state']=='accepted':
        title=q.rstrip('？?')
        if '内部编号' in q:title='知识库面板的内部编号和程序日志显示规则'
        tid=digest('decision',s['project'],q,v)[:12]
        if not topic(c,tid):
            refs={s['id']:s['hash']}
            if s['kind']!='fragment':refs[prev['id']]=prev['hash']
            store_topic(c,tid,s['project'],title,title+' '+v,'已采纳 · 设计决策',title+'。已选择「'+v+'」。仅说明当时的决定，实际效果需另行验证。',[['原始问题',q],['明确选择',v]],refs,{key:card['version']},[],'active')
    if card['state']=='candidate':
        from coverage import materialize
        materialize(c,key)
    return result

def proof_topic(c,key,s):
    from topics import topic,store_topic
    card=one(c,"select * from cards where id=? and state='verified' and verification='source'",key)
    if not card:return
    k=digest('proof',key)[:12]
    old=topic(c,k)
    if old and (old['state']!='active' or json.loads(old['members']).get(key)==card['version']):return
    store_topic(c,k,s['project'],card['title']+' · 源码定位',card['title'],'源码已核对',card['claim'],[['核验边界','只验证符号位置，不能证明运行时行为。']],{s['id']:s['hash']},{key:card['version']},[],'active')

