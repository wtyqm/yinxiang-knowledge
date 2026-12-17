"""Explicit knowledge sources for the single AgentTools pilot."""
from base import *
from collections import Counter
import ast

PROJECT='AgentTools'
MID='yinxiang-knowledge'
FILES="""guide_maintenance.py brief_notices.py dialog.py guide_refresh.py intake_nav.py diagnostics.py guide_intake.py guide_store.py guide_tool_sources.py guide_model.py guide_build.py guide_review.py guide_service.py
guide_cloud.py guide_search.py knowledge_terms.py retrieve.py indexer.py guides.js remote.cjs bridge.ps1 guide-schema.json
guide_updates.py knowledge-guide.md""".split()
MODULE=dict(id=MID,project=PROJECT,name='印象笔记知识库',
 scope='知识库资料入口、会话收集、增量提炼与复核、更新详情、云端发布及自动检索。区分实现和历史设计背景。',
 terms='印象笔记 知识库 知识中心 更新详情 增量 检索 提炼 复核 专题 发布 Agent工具流 L1 L2',
 roots=FILES,exclude='',enabled=True)
def install(c):
    record=one(c,'select project from guide_modules where id=?',MID)
    if record and record[0]!=PROJECT: raise ValueError('模块编号冲突')
    c.execute('insert or ignore into guide_modules(id,project,settings) values(?,?,?)',
              (MID,PROJECT,json.dumps(MODULE,ensure_ascii=False)))

def anchors(f,s):
    if f.suffix=='.py':
        tree=ast.parse(s)
        for node in tree.body:
            if isinstance(node,(ast.ClassDef,ast.FunctionDef,ast.AsyncFunctionDef)):
                yield node.lineno,node.name
                if isinstance(node,ast.ClassDef):
                    for fn in node.body:
                        if isinstance(fn,(ast.FunctionDef,ast.AsyncFunctionDef)):
                            yield fn.lineno,node.name+'.'+fn.name
    elif f.suffix=='.md':
        for i,line in enumerate(s.splitlines(),1):
            if line.startswith('#'):yield i,line.lstrip('# ').strip()
    else:
        for i,line in enumerate(s.splitlines(),1):
            match=re.match(r'^(?:(?:export\s+)?(?:async\s+)?function\s+|(?:const|let)\s+)([\w$-]+)',line,re.I)
            if match: yield i,match[1]

tool=re.compile(r'印象笔记(?:知识库|知识中心)|知识库|知识中心|知识提炼|更新详情|知识检索|跨项目检索|知识地图|Agent\s*工具流|guide_(?:build|search|store|cloud|service|review)|retrieve\.py',re.I)
dev=re.compile(r'修复|漏检|没检索|失效|调试|识别|追踪|复核|异常|失败|增量|模块|开发|机制|方案|提炼|逻辑|架构|版本|新建|改进|增加|支持|优化|功能|原因|设计|改造|接入|更新详情|如何实现|跨项目')
use=re.compile(r'(?:用|查阅|查下|参考|查询|搜|查看|根据|查一下|读取|结合).{0,8}知识库|知识库(?:里|中|查|搜)|(?:不要|不用|跳过).{0,8}知识')
business=re.compile(r'ProjectW|IClient|[WI]项目|交互退出|座椅|相机模块|Lua|Azure|UE[45]|客户端|考勤|打卡|\.cpp|E:\\|业务代码',re.I)
generated=re.compile(r'^(?:00 项目知识地图|L[12]\s*·|〔主题 |知识简报·)')
def sentences(s):
    s=re.sub(r'(?s)【知识简报·.*?【完·.*?】|```.*?```','',s)
    return [x.strip(' >*-\t') for x in re.split(r'[\n。！？；]|[，,](?=同时|顺便|另外|修复)',s)
            if 3<=len(x.strip())<=450 and safe(x) and not re.search(r'历史参考资料|本地项目文档|知识简报·|https?://|[A-Z]:[\\/]|[\w.-]+@[\w.-]+|[0-9a-f]{16,}',x,re.I)]

def classify(title,u,a,prior=''):
    if generated.match(title):return '', 'generated'
    question=sentences(u)
    selected=bool(re.match(r'^> [^\n]+[？?]\s*\n',u))
    context=bool(tool.search(title+' '+prior))
    direct=[x for x in question if tool.search(x) and dev.search(x) and not use.search(x) and not business.search(x)]
    if not direct and not (context and (selected or dev.search(u)) and not use.search(u) and not business.search(u)):
        return '', 'mixed' if business.search(u) and tool.search(u) else 'unrelated'
    if not direct and not tool.search(u) and not selected and not re.search('提炼|知识|检索|专题|增量更新',u):return '', 'unrelated'
    lines=direct or [x for x in question if dev.search(x) and not business.search(x)]
    if selected and question and not business.search(question[-1]):lines.append('选择 '+question[-1])
    for x in sentences(a):
        if tool.search(x) and dev.search(x) and not (business.search(x) or use.search(x)):
            lines.append(x)
    content='。'.join(dict.fromkeys(lines))[:1200]
    return content, 'included' if content else 'empty'

def history(c):
    # Cache only eligible excerpts. Never copy entire discussions or rejected text.
    cached={r['source']:r for r in c.execute('select * from tool_fragments')}
    seen=set();unique=set();prev={};updates=[]
    version=digest((HERE/'guide_tool_sources.py').read_bytes().hex())
    for r in c.execute("""select id,sid,tid,title,user,answer,hash,rank from sources
           where kind in ('mirror','archive') and guid!=? and tid not like '%/plan/%' order by sid,tid,id""",(DENY,)):
        key=r['id'];seen.add(key)
        prior=prev.get(r['sid'],'')
        prev[r['sid']]=r['user'][:220]
        fingerprint=digest(version,r['hash'],prior)
        old=cached.get(key)
        if old and old['fingerprint']==fingerprint:body=old['body']
        else:
            body,reason=classify(r['title'],r['user'],r['answer'],prior)
            updates.append((key,fingerprint,body,reason))
        if not body or digest(body) in unique:continue
        unique.add(digest(body))
        yield key,body,r['rank'] or 0
    if updates or cached.keys()-seen:
        c.executemany('insert or replace into tool_fragments values(?,?,?,?)',updates)
        c.executemany('delete from tool_fragments where source=?',[(k,) for k in cached.keys()-seen])

def collect(m,c,add,only=None):
    if m['id']!=MID or not m['roots'] or not set(m['roots'])<=set(FILES):raise ValueError('请使用试点资料清单')
    for name in sorted(set(m['roots'])|{'guide_maintenance.py','brief_notices.py','guide_intake.py','dialog.py','guide_refresh.py','intake_nav.py','diagnostics.py'}):
        if only and only!=name:continue
        f=HERE/name
        if f.is_symlink() or f.resolve().parent!=HERE or not f.is_file():raise ValueError('入口不可用 '+name)
        raw=f.read_bytes()
        if len(raw)>4000000:raise ValueError('文件过大 '+name)
        sha=hashlib.sha256(raw).hexdigest()
        s=raw.decode('utf-8-sig')
        # Source constants are not business evidence.
        s=re.sub(r'(?i)\b[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\b','<id>',s)
        lines=s.splitlines()
        blocks=[(1,'入口'),*anchors(f,s),(len(lines)+1,'')]
        n=Counter()
        for (i,label),(end,_) in zip(blocks,blocks[1:]):
            txt='\n'.join(lines[i-1:end-1]).strip()
            if not txt:continue
            n[label]+=1
            loc=name+'#'+label+('~'+str(n[label]) if n[label]>1 else '')
            for pos in range(0,len(txt),4600):
                add('doc' if f.suffix=='.md' else 'code',loc+('@'+str(pos) if pos else ''),txt[pos:pos+4600],sha)
    if only:return
    for key,body,rank in history(c):
        add('history',key+'#开发记录','开发讨论，仅作历史背景。'+body,'',rank)

