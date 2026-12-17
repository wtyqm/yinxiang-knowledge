"""Turn-local routing and chapter validity. No network calls or model invocation."""
from guide_store import *
import diagnostics as dg
import uuid
active=None
BOX=DATA/'session-receipts'
TOOLS='AgentTools'
def enabled():
    return cfg().get('dialog',True) and not (DATA/'pause-dialog').exists()
def feature(name):
    return cfg().get('dialog_'+name,True)

def begin_turn(c):
    # Bound contention with other prompts. Acquire before reading mutable focus.
    if not c.in_transaction:
        c.execute('pragma busy_timeout=650')
        c.execute('begin immediate')

def schema(c):
    for ddl in (
      'yx_topics(s,p,k,label,terms,last,primary key(s,p,k))',
      'yx_round(s,t,home,seq integer primary key autoincrement,at,info,closed default 0,unique(s,t))',
      'yx_chapter(s,p,g,k,stamp,refs,topics,holds,notified,seen,primary key(s,p,g,k))',
      'yx_evidence(s,p,t,topic,kind,scope,summary,proof,seq integer primary key autoincrement,unique(s,p,t,topic,kind,scope,summary,proof))',
      'yx_delivery(s,t,batch primary key,payload,stamp)',
      'yx_focus(s,home,p,k,primary key(s,home))'):
        c.execute('create table if not exists '+ddl)
    c.execute('create index if not exists yx_pending on yx_delivery(s,t)')
def valid(x):
    return bool(re.fullmatch('[a-f0-9-]{36}',x or ''))
def marker(s,t,kind):
    if not valid(s) or not valid(t):raise ValueError('invalid binding')
    return BOX/(s+'_'+t+'.'+kind)
def read_round(c,s,t):
    return one(c,'select * from yx_round where s=? and t=?',s,t)
def finish_previous(c,s):
    # Receipts originate in the outer bridge, only after stdout arrived intact.
    for d in c.execute('select * from yx_delivery where s=?',(s,)).fetchall():
        f=marker(s,d['t'],'ack')
        if f.exists() and f.read_text('utf-8-sig').strip()==d['batch']:
            for rec in json.loads(d['payload']):
                p,g,k,fp,op,v,hit=rec
                if op=='notify':
                    c.execute('update yx_chapter set notified=? where s=? and p=? and g=? and k=? and holds=?',(fp,s,p,g,k,fp))
                elif op=='nav':
                    c.execute('replace into guide_seen values(?,?,?,?,?,?)',(s,g,k,v,fp,now()))
                elif c.execute("update yx_chapter set seen=? where s=? and p=? and g=? and k=? and stamp=? and holds='{}'",(fp,s,p,g,k,fp)).rowcount:
                    if op=='sent':
                        c.execute("replace into guide_seen values(?,?,?,?,?,?)",(s,g,k,v,'',now()))
                        c.execute('insert into guide_hits values(?,?,?,?,?,?,?)',hit)
        elif now()-d['stamp']<3600:continue
        c.execute('delete from yx_delivery where batch=?',(d['batch'],))

def consume_receipt_files(c,s):
    # Only clean up receipts whose database transaction is already committed.
    if not BOX.exists():return
    for f in BOX.glob(s+'_*.ack'):
        if not one(c,'select 1 from yx_delivery where s=? and t=?',s,f.stem[37:]):
            with contextlib.suppress(OSError):f.unlink()
def pending_prompt(s,t):
    f=ROOT/'pending'/f'{s}_{t}.json'
    obj=load(f,{})
    if obj.get('session_id')==s and obj.get('turn_id')==t:return obj.get('user','')
    return ''
def compact_event(path,s):
    # Only read a bounded tail of this session. Ignore arbitrary transcript text.
    if not path:return ''
    f=Path(path)
    if not f.name.endswith(s+'.jsonl') or not f.is_file():return ''
    with f.open('rb') as fd:
        fd.seek(max(0,f.stat().st_size-196608))
        lines=fd.read().splitlines()
    for raw in reversed(lines):
        if b'compacted' not in raw:continue
        try:r=json.loads(raw)
        except ValueError:continue
        if isinstance(r,dict) and (r.get('type')=='compacted' or r.get('type')=='event_msg' and (r.get('payload') or {}).get('type')=='context_compacted'):
            return digest(raw.decode())[:16]
    return ''

# A file edit is a reason to re-check the original referenced fragments.
# Reuse the indexer's splitter to keep labels, chunking and cleanup identical.
def verify_refs(c,g,sec,cache,deadline=None):
    ids=set(sec.get('refs',[]))
    rows=c.execute("""select r.part,r.hash as expected,p.* from guide_refs r
        left join guide_parts p on p.id=r.part and p.m=? where r.id=? and r.section=? order by r.part""",
        (g['m'],g['id'],sec['key'])).fetchall()
    refs=[(r['part'],r['expected'],r['loc']) for r in rows]
    fp=digest(sec['body'],refs)
    if not ids or ids!={r['part'] for r in rows}:return fp,refs,'引用不完整'
    for r in rows:
        if not r['loc'] or not r['expected'] or r['hash']!=r['expected']:return fp,refs,'依据缺失或索引已变'
        if r['kind'] not in ('doc','code'):continue
        name=r['loc'].split('#')[0]
        key=(g['project'],g['m'],name)
        if key not in cache:
            try:
                if deadline and time.monotonic()>deadline:raise TimeoutError
                root=project(g['project'])
                path=local(root,name)
                if path.stat().st_size>4000000:raise ValueError
                raw=path.read_bytes()
                h=hashlib.sha256(raw).hexdigest()
                cache[key]=(h,raw)
            except TimeoutError:return fp,refs,'核验预算不足'
            except (OSError,ValueError,KeyError):cache[key]=(None,None)
        h,raw=cache[key]
        if not h:return fp,refs,'来源不可读'
        if h==r['filehash']:continue
        if key+('pieces',) not in cache:
            if deadline and time.monotonic()>deadline:return fp,refs,'核验预算不足'
            m=one(c,'select settings from guide_modules where id=? and project=?',g['m'],g['project'])
            if not m:return fp,refs,'模块缺失'
            try:
                from guide_store import parts
                fields=parts(json.loads(m[0]),c,only=name)
                cache[key+('pieces',)]=fields
            except (ValueError,OSError,SyntaxError,KeyError,UnicodeError):return fp,refs,'片段无法核实'
        live=cache[key+('pieces',)].get(r['part'])
        if not live or live['hash']!=r['expected']:return fp,refs,'关联片段变化'
    return fp,refs,''

LABELS=[
 ('指定收录',r'(?:人工|手工|指定|手动)收录|收录(?:会话|任务|进度|失败|审批)|会话.{0,6}收录'),
 ('性能采集',r'utrace|性能采集|性能录制'),
 ('角色移动',r'角色移动|移动状态机|移动机制'),
 ('检索策略',r'多轮|多轮次|主题切换|会话内|知识失效|上下文压缩|知识库的检索|检索策略|检索机制'),
 ('检索入口',r'检索入口|检索超时|检索.*简报|简报.*检索|自动检索|召回|漏检'),
 ('后台维护',r'后台|常驻|心跳|进程|停机'),
 ('定时恢复',r'巡检|每.{0,4}小时检查|自动恢复|计划任务.{0,12}后台'),
 ('提炼调度',r'定时提炼|知识提炼.{0,10}(?:计划任务|定时任务|调度)'),
 ('知识目录界面',r'知识目录.{0,6}(?:页面|界面|筛选)|模块管理|模块概览'),
 ('交互退出',r'交互退出|退出交互|LeaveInteract|退出流程'),
 ('相机',r'相机|镜头|Camera'),
 ('交互',r'交互|椅子|座椅|Interact'),
 ('动画加载',r'动画.{0,6}加载|异步播放')]
def tags(q):
    result=[a for a,b in LABELS if re.search(b,q,re.I)]
    if '定时恢复' in result and '后台维护' in result:result.remove('后台维护')
    if '后台维护' in result and '检索入口' in result and re.search('后台.*运行',q):result.remove('检索入口')
    if '交互退出' in result:result.remove('交互')
    return result
def signals(q):
    return set(re.findall(r'[\w.]{3,}',q,re.ASCII)) | set(re.findall('超时|碰撞|动画|移动|更新|审批|同步|恢复|检索|停机|配置|退出|失效|切换',q)) | set(tags(q))
def topic_label(q):
    return re.sub(r'^(?:请|帮我|看看|分析|继续|回到|关于|检查|一下)+','',brief(q,36)).strip()[:24] or '当前问题'
def selected(q,old):
    lines=q.splitlines()
    quote=' '.join(x.lstrip('> ').strip() for x in lines if x.strip().startswith('>'))
    body='\n'.join(x for x in lines if not x.strip().startswith('>')).strip()
    if not body:return q,False
    answer=body.splitlines()[0].strip().strip('*')
    hit=answer in old.get('choices',[]) or (quote and ('？' in quote or '?' in quote) and len(answer)<=90 and not re.search('[?？]|^(?:另外|为什么|能否|如何|请查)',answer))
    return body,bool(hit)
def latest(c,s,h):
    return one(c,'select * from yx_round where s=? and home=? order by seq desc limit 1',s,h)
def neutral(x):
    return re.sub(r'[\r\n\[\]{}<>|]',' ',brief(x,60))
def tie_break(q,rows,keys):
    labels=tags(q)
    scores=[]
    for r in rows:
        same=keys.intersection(json.loads(r['terms']))
        score=(10 if r['label'] in labels or r['label'] in q else 0)+sum(8 if x.isascii() else 2 for x in same)
        if score:scores.append((score,r))
    scores.sort(key=lambda x:-x[0])
    if not scores:return None,[]
    if len(scores)>1 and scores[0][0]-scores[1][0]<3:
        return None,[a[1] for a in scores[:2]]
    best=scores[0][1]
    if scores[0][0]<4 and not re.search('刚才|上面|这个|那个|前面|继续|之前|它',q):return None,[]
    if labels and best['label'] not in labels and scores[0][0]<8:return None,[]
    return best,[]


class Session:
    def __init__(self,c,s,t,home,bridge=False):
        self.c,self.s,self.t,self.home,self.bridge=c,s,t,home,bridge
        self.cache={}
        self.info={'routes':[],'candidates':[],'skip':[]}
        self.topic=''
        self.receipts=[]
        self.notes=[]
        self.limit=None
        self.checked={}
        schema(c)
        finish_previous(c,s)
    def topics(self,p):
        return self.c.execute('select * from yx_topics where s=? and p=? order by last desc',(self.s,p)).fetchall()
    def focus(self):
        return one(self.c,'select a.* from yx_focus f join yx_topics a on f.s=a.s and f.p=a.p and f.k=a.k where f.s=? and f.home=?',self.s,self.home)
    def choose(self,p,k):
        self.c.execute('replace into yx_focus values(?,?,?,?)',(self.s,self.home,p,k))
        self.topic=k
    def save(self):
        self.c.execute('insert into yx_round(s,t,home,at,info) values(?,?,?,?,?) on conflict(s,t) do update set info=excluded.info where home=excluded.home',
                       (self.s,self.t,self.home,now(),pack(self.info)))
    def route(self,p,q,follow=False):
        rows=self.topics(p)
        focus=self.focus()
        if focus and focus['p']!=p:focus=None
        from knowledge_terms import lexicon,analyse
        words=lexicon(self.c,p)
        keys=signals(q)|{w for w in analyse(q,words).keys if w in words and w not in ('知识库','当前','系统','工具','功能','问题','印象笔记','检索','自动','处理','状态')}
        best,candidates=tie_break(q,rows,keys)
        if follow and focus:best,candidates=focus,[]
        if candidates:
            self.info['candidates'] += [[p,r['k'],neutral(r['label']),r['last']] for r in candidates]
            return None
        if not best and not tags(q) and re.search('刚才那个|前面那个|之前那个',q) and len(rows)>1:
            self.info['candidates'] += [[p,r['k'],neutral(r['label']),r['last']] for r in rows[:2]]
            return None
        if not best and focus and not tags(q) and re.search(r'^(继续|为什么|怎么|然后|这个|它|上述|该|再|刚才|那么|那|能否|是否|如何|还有|按这个)',q):best=focus
        labels=tags(q)
        label=best['label'] if best else (labels[0] if labels else topic_label(q))
        if not best and '定时恢复' in labels:label='定时恢复'
        k=best['k'] if best else digest(p,label,self.t)[:12]
        before=set(json.loads(best['terms'])) if best else set()
        if follow:keys=set()
        state='new' if not best else ('resume' if not focus or best['k']!=focus['k'] else 'deepen' if keys-before else 'continue')
        parent=''
        if not best and focus and label=='定时恢复' and focus['label']=='后台维护':
            parent=focus['k'];state='child'
        self.c.execute('replace into yx_topics values(?,?,?,?,?,?)',(self.s,p,k,label,pack(sorted(before|keys)[:48]),self.t))
        self.info['routes'].append(dict(p=p,k=k,label=label,action=state,parent=parent))
        self.choose(p,k)
        return state
    def guard(self,g,sec,full=False):
        p,gid,key=g['project'],g['id'],sec['key']
        ident=(self.s,p,gid,key)
        if ident not in self.checked:
            dg.step('verify')
            try:fp,refs,why=verify_refs(self.c,g,sec,self.cache,self.limit)
            finally:dg.step('search')
            from guide_maintenance import mark
            why=mark(self.c,g,sec,why)
            old=one(self.c,'select * from yx_chapter where s=? and p=? and g=? and k=?',*ident)
            holds=json.loads(old['holds']) if old else {}
            topics=set(json.loads(old['topics'])) if old else set()
            seen=old['seen'] if old else ''
            notified=old['notified'] if old else ''
            if old and old['stamp']!=fp:holds['revision']='章节或依据版本变化'
            if not old:
                if one(self.c,"select 1 from guide_seen where sid=? and id=? and section=? and v=? and state=''",self.s,gid,key,g['version']):
                    seen='legacy'
                for ev in self.c.execute("select * from yx_evidence where s=? and p=? and kind not in ('review','withdraw')",(self.s,p)):
                    target=ev['scope']
                    if target==gid+'/'+key or target=='topic' and ev['topic']==self.topic or any(target==r[0] or target in (r[2] or '') for r in refs):
                        holds[ev['kind']+':'+target]='会话依据已更新'
            if why and why!='核验预算不足':holds['source']=why
            if not why and holds and get(self.c,'guide.audited.'+gid+'/'+key)==fp and not get(self.c,'guide.recheck.'+gid+'/'+key):
                # Only remove source/version holds for this exact audited revision.
                for name in ('revision','source','missing'):holds.pop(name,None)
                if old and old['holds']!=pack(holds):seen=''
            if old and holds!=json.loads(old['holds']):notified=''
            if self.topic:topics.add(self.topic)
            row=[fp,pack(refs),pack(sorted(topics)),pack(holds),notified,seen]
            self.c.execute('replace into yx_chapter values(?,?,?,?,?,?,?,?,?,?)',(*ident,*row))
            self.checked[ident]=(fp,holds,why,seen)
            if holds or why:self.info['skip'].append([gid,key,list(holds.values()) or [why]])
        fp,holds,why,seen=self.checked[ident]
        if self.topic:
            r=one(self.c,'select topics from yx_chapter where s=? and p=? and g=? and k=?',*ident)
            ts=set(json.loads(r[0]))
            if self.topic not in ts:
                ts.add(self.topic)
                self.c.execute('update yx_chapter set topics=? where s=? and p=? and g=? and k=?',(pack(sorted(ts)),*ident))
        return '、'.join(holds.values()) or why
    def seen(self,g,sec):
        item=self.checked[self.s,g['project'],g['id'],sec['key']]
        return item[0]==item[3]
    def record(self,g,sec,hit):
        fp=self.checked[self.s,g['project'],g['id'],sec['key']][0]
        self.receipts.append([g['project'],g['id'],sec['key'],fp,'sent',g['version'],hit])
    def watch(self,p,k,resume=False):
        if not k:return
        c=self.c
        saved=self.topic
        self.topic=k
        menu=[]
        for r in c.execute("select * from yx_chapter where s=? and p=? and exists(select 1 from json_each(topics) where value=?)",(self.s,p,k)).fetchall():
            g=one(c,"select * from guides where id=? and project=? and state='published'",r['g'],p)
            sec=next((x for x in json.loads(g['body']) if x['key']==r['k']),None) if g else None
            ident=(self.s,p,r['g'],r['k'])
            if sec:
                reason=self.guard(g,sec)
            else:
                holds=json.loads(r['holds']);holds['missing']='原章节已移除'
                c.execute('update yx_chapter set holds=? where s=? and p=? and g=? and k=?',(pack(holds),*ident))
                reason=holds['missing']
            ref=r['g']+'/'+r['k']
            if reason:
                value=one(c,'select holds from yx_chapter where s=? and p=? and g=? and k=?',*ident)[0]
                if resume or r['seen'] and (value!=r['notified'] or value=='{}'):
                    line='暂停引用 '+ref+'（'+reason+'），请核对现状。'
                    if line not in self.notes and (resume or sum(map(len,self.notes))+len(line)<850):
                        self.notes.append(line)
                        if value!='{}':self.receipts.append([p,r['g'],r['k'],value,'notify',0,None])
            elif resume:menu.append(ref+' '+neutral(sec['heading']))
        if resume:
            decisions={}
            for row in c.execute("select scope,summary,kind from yx_evidence where s=? and p=? and topic=? and kind in ('decision','withdraw') order by seq",(self.s,p,k)):
                if row['kind']=='withdraw':decisions.pop(row['scope'],None)
                else:decisions[row['scope']]=row['summary']
            self.notes+=['已确认决策 '+v for v in decisions.values()]
            self.notes+=['有效目录 '+m for m in menu]
        self.topic=saved
    def seal(self):
        if not self.receipts:return ''
        batch=uuid.uuid4().hex
        self.c.execute('insert into yx_delivery values(?,?,?,?,?)',(self.s,self.t,batch,pack(self.receipts),now()))
        return batch
    def evidence(self,p,k,kind,scope_,summary,proof):
        self.c.execute('insert or ignore into yx_evidence(s,p,t,topic,kind,scope,summary,proof) values(?,?,?,?,?,?,?,?)',
                       (self.s,p,self.t,k,kind,scope_,summary,proof))
    def process(self,e):
        import retrieve as rt,guide_search as gs
        p,s,t,c=self.home,self.s,self.t,self.c
        old=latest(c,s,p)
        prev=json.loads(old['info']) if old else {}
        prior=read_round(c,s,t)
        if prior and (prior['closed'] or prior['home']!=p or old['t']!=t):
            dg.skip('跳过过期轮次')
            return []
        if prior and prev.get('selected'):
            dg.skip('保留已确认主题')
            return []
        self.limit=self.limit or time.monotonic()+.90
        q,choice=selected(rt.request_text(e['prompt']),prev)
        oldfocus=self.focus()
        simple=bool(re.fullmatch(r'(?:好[的]?|继续|同意|可以|收到|嗯|执行|按这个做|就按这个做|开始实施)[，。！ ]*(?:继续|执行|吧)?[。！ ]*',q))
        self.info['choice']=choice
        try:compact=compact_event(e.get('transcript'),s)
        except OSError:compact=''
        if compact:self.info['compact']=compact
        restore=bool(e.get('restore') or compact and not one(c,"select 1 from yx_round where s=? and home=? and json_extract(info,'$.compact')=? and t!=?",s,p,compact,t))
        restore=restore and feature('resume')
        if choice:
            parts=re.split(r'(?:\n+|[，。；])(?:另外|同时请|顺便|还有)',q,maxsplit=1)
            if feature('feedback') and oldfocus and old and (parts[0].strip() in prev.get('choices',[]) or re.match('^(同意|确认|确定|选|按这个)',parts[0])):
                self.evidence(oldfocus['p'],oldfocus['k'],'decision','choice:'+old['t'],neutral(parts[0]),t)
            if len(parts)>1:q=parts[1];choice=False
        follow=simple or choice
        routes=[]
        if follow:
            if oldfocus:routes=[(oldfocus['p'],q,'')]
            dg.skip('未检索 · 已确认选项' if choice else '未检索 · 简短确认')
        else:
            routes=rt.route(c,p,q,s,True,detailed=True)
            if re.search('检索超时|检索入口',q) and re.search('后台|进程',q) and re.search('顺便|同时|另外|以及|并且',q):
                clauses=re.split('顺便|同时|另外|以及|并且',q,maxsplit=1)
                if all(clauses) and not re.search('交互|相机|角色|业务|动画|[WI]项目',q):
                    routes=[(TOOLS,part,' 印象笔记知识库') for part in clauses]
            related=oldfocus and oldfocus['p']==TOOLS and re.search('后台|简报|检索|知识|进程|启动|停[止机]|计划任务|自动恢复|超时|继续|这个|刚才|上面',q)
            tool=bool(re.search('知识库.{0,12}(?:后台|多轮|运行|简报|检索策略|失效)|多轮.{0,10}(?:检索|搜[索素])|(?:继续|回到|切回).{0,12}(?:知识库|检索机制|检索策略)',q))
            # Decide between eligible partitions before a per-project focus can be dropped.
            vague=re.fullmatch(r'(?:那|那么|请问|我|现在|目前|的|该|应该|这个|那个|它|这|还|一直|如何|怎么|为什么|是|显示|处理|状态|待处理|没变化|没有变化|没动静|进度|了|办|呢|啊|[\s，,。？！?!])+',q)
            if vague and len(routes)==1 and not restore and not rt._SWITCH.search(q):
                possibilities=[]
                for dest in dict.fromkeys((p,TOOLS)):
                    for row in self.topics(dest):
                        if re.search('状态|移动|收录|进度|任务|复核',row['label']) or row['label']=='指定收录':
                            possibilities.append(row)
                picked=prev.get('selected') or prev.get('resolved')
                if oldfocus and picked==oldfocus['k'] and any(v['k']==picked for v in possibilities):
                    self.info['resolved']=picked
                    anchor=oldfocus['label'] if oldfocus['label'] in {tag for tag,_ in LABELS} else ''
                    routes=[(oldfocus['p'],anchor+' '+q,'')]
                elif len(possibilities)>1:
                    self.info['candidates']=[[v['p'],v['k'],dg.display(v['label'],32) or '已有主题',v['last']] for v in possibilities[:5]]
                    routes=[]
                elif oldfocus and (not possibilities or possibilities[0]['k']==oldfocus['k']):
                    anchor=oldfocus['label'] if oldfocus['label'] in {tag for tag,_ in LABELS} else ''
                    routes=[(oldfocus['p'],anchor+' '+q,'')]
            if not vague and (tool or related) and len(routes)==1 and not rt.BUSINESS.search(q) and not rt._SWITCH.search(q):
                routes=[(TOOLS,q,' 印象笔记知识库')]
        lines=[]
        for dest,body,hint in routes:
            if not feature('routing') and not follow:
                dg.skip('主题路由已暂停')
                if oldfocus:self.watch(oldfocus['p'],oldfocus['k'])
                break
            if dest==TOOLS and rt.INTAKE.search(body) and not follow and not body.startswith('指定收录 '):
                body='指定收录 '+body
            state=self.route(dest,body,follow)
            if not state:continue
            self.watch(dest,self.topic,restore)
            if follow or restore:continue
            if state=='continue' and prev.get('query')==digest(body) and prev.get('success') and not self.info['skip'] and not one(c,'select 1 from yx_delivery where s=?',s):
                if prev.get('catalog')==catalog_stamp(c,dest):
                    self.info.update(query=prev['query'],catalog=prev['catalog'],success=True)
                    dg.skip('未检索 · 同题重复');continue
            self.info['query']=digest(body)
            self.info['catalog']=catalog_stamp(c,dest)
            if time.monotonic()>=self.limit:
                dg.skip('暂缓 · 核验预算不足');continue
            intent=self.info['routes'][-1]['label']
            # Distinguish the OS watchdog from in-product extraction schedules.
            self.worker_only=dest==TOOLS and intent in ('定时恢复','后台维护') and not re.search('提炼|发布调度',body)
            if dest==TOOLS and intent=='检索策略' and not re.search(r'[A-Za-z_][A-Za-z_0-9]{3,}|界面|页面|目录|索引|失效|跨项目|验证',body):
                body='检索'
            start=len(lines)
            limit=1250//len(routes)
            if dest==TOOLS and rt.INTAKE.search(body):limit-=180
            lines+=gs.context(c,dest,body+hint,s,False,limit=limit,original=body,writes=[])
            trace=dg.latest_trace()
            if trace is not None:
                trace['decision']=state
                trace['reason']='独立分查' if len(routes)>1 else '收录任务' if rt.INTAKE.search(body) else '延续主题' if state!='new' else '工具意图' if dest==TOOLS else '工作分区'
            if dest==TOOLS and rt.INTAKE.search(body) and not restore and not gs.identifiers(body):
                from intake_nav import navigation
                extra=navigation(self,c,body,trace,1250//len(routes)-sum(map(len,lines[start:])))
                if extra and sum(map(len,lines[start:]))+len(extra)<1250//len(routes):lines.append(extra)
                if not extra and len(lines)==start and not self.info['skip']:
                    self.notes.append('指定收录未加载新指引，请核对当前任务状态与已返回的依据。')
        cand=self.info['candidates']
        if cand:
            self.notes.append('主题待选，仅导航。结合对话用 session-select 选定后再按需查阅有效章节，仍无法判断才向用户询问。'+pack([r[:3] for r in cand]))
            if not lines:
                dg.skip('候选待选')
                if dg.active is not None:
                    dg.active['routes']=[dict(project=p,results=[],note='主题待选') for p in dict.fromkeys(row[0] for row in cand)]
        self.info.setdefault('success',bool(lines))
        if restore:self.info['restore']=True
        if self.info['skip'] and lines and len(routes)>1:
            self.notes.append('分查中有章节暂停，未返回的部分请核对当前依据。')
        if self.info['skip'] and not lines and not cand:
            dg.skip('章节暂停或待核实')
            if not self.notes:self.notes.append('相关章节暂停或待核实，请核对当前依据。')
        if self.info['routes']:
            mode='both' if len(routes)>1 else 'tool' if routes[0][0]==TOOLS else 'business' if p in ('ProjectW','IClient') else ''
            if one(c,"select 1 from sqlite_master where name='tool_context'"):
                c.execute('replace into tool_context values(?,?,?,?)',(s,p,now(),mode))
        self.save()
        return lines


def catalog_stamp(c,p):
    return digest([tuple(r) for r in c.execute("select id,version from guides where project=? and state='published' order by id",(p,))])

def handle(c,e,p):
    global active
    s,t,q=e['sid'],e['tid'],e['prompt']
    if not safe(q) or len(q)>3000 or re.search('(?:不要|不用|别|跳过|禁用|不)(?:自动)?(?:加载|查阅|查|用|使用|参考|看|读取|注入|访问)?(?:历史|知识库|知识地图|项目知识|以前的记录)|不引用|跳过知识',q):
        dg.skip('未检索 · 主动跳过或输入受限');return []
    # Resolve Python imports before holding the global SQLite writer lock.
    import guide_search,knowledge_terms,guide_tool_sources,ast,intake_nav
    try:
        with c:
            deadline=time.monotonic()+.90
            dg.step('lock')
            begin_turn(c)
            dg.step('search')
            x=active=Session(c,s,t,p,e.get('bridge'))
            x.limit=deadline
            lines=x.process(e)
            dg.step('commit')
            batch=x.seal()
            if batch and not x.bridge:
                BOX.mkdir(exist_ok=True)
                marker(s,t,'ack').write_text(batch,'ascii')
                finish_previous(c,s)
        dg.step('receipt')
        if batch and x.bridge:print('YX-ACK '+batch)
        if len(''.join(x.notes))>1400 and x.info.get('restore'):
            print('恢复记录较多，使用 session-resume 分页查看全部决策、目录和暂停状态。')
            for n in x.notes:
                if not n.startswith('有效目录'):print(n)
        else:
            for n in x.notes:print(n)
        if x.info['routes'] or x.info['candidates']:
            routes=','.join(r['p']+'/'+r['k'] for r in x.info['routes'])
            print('会话主题 '+routes+' 本轮 '+t+'。主题不符、决定变更、修改或验证时按 yinxiang-knowledge 技能在答复前用 session-select / session-evidence 反馈；上下文缺失时用 session-resume。候选只作导航，暂停章节不得引用。')
        return lines
    finally:active=None

def local_cli(c,p):
    global active
    s=os.getenv('CODEX_THREAD_ID','')
    if not valid(s):return
    home=scope(os.getcwd())
    if p not in (home,TOOLS):raise SystemExit('项目分区不符，请在绑定的项目目录查询')
    active=Session(c,s,'',home)
    f=active.focus()
    if f and f['p']==p:active.topic=f['k']
    return active

def close_turn(c,obj):
    started_at=time.monotonic()
    s,t=obj['sid'],obj['tid']
    if not valid(s) or not valid(t):return
    with c:
        begin_turn(c)
        schema(c)
        r=read_round(c,s,t)
        if not r or r['closed']:return
        x=Session(c,s,t,r['home'])
        info=json.loads(r['info'])
        info['choices']=[neutral(v) for v in obj.get('choices',[]) if safe(v)][:8]
        for item in info['routes']:
            x.watch(item['p'],item['k'])
        for row in c.execute("select p,k from yx_topics where s=? and p in (?,?) order by last desc limit 12",(s,r['home'],TOOLS)):
            if time.monotonic()-started_at>.65:break
            if not any(it['k']==row['k'] for it in info['routes']):x.watch(row['p'],row['k'])
        c.execute('update yx_round set info=?,closed=1 where s=? and t=?',(pack(info),s,t))
    consume_receipt_files(c,s)

def cli(c,a):
    s=os.getenv('CODEX_THREAD_ID','')
    t=a.turn or os.getenv('CODEX_TURN_ID','')
    home=scope(os.getcwd())
    if not valid(s):raise SystemExit('缺少真实会话绑定')
    if not enabled():raise SystemExit('会话保护暂停')
    schema(c)
    r=latest(c,s,home)
    if not r:raise SystemExit('本会话未建立主题')
    read=a.command=='session-resume'
    if not read and not feature('feedback'):raise SystemExit('会话反馈已暂停')
    if read and not feature('resume'):raise SystemExit('会话恢复已暂停')
    if not read and (t!=r['t'] or r['closed'] or not valid(t) or not pending_prompt(s,t)):
        raise SystemExit('未绑定当前待处理轮次，拒绝写入')
    if os.getenv('CODEX_TURN_ID') and not read and os.getenv('CODEX_TURN_ID')!=t:raise SystemExit('轮次不符')
    with c:
        # Avoid changing focus or holds using a stale turn checked before the lock.
        if not c.in_transaction:c.execute('begin immediate')
        current=latest(c,s,home)
        if current['seq']!=r['seq'] or not read and current['closed']:raise SystemExit('轮次已经更新')
        r=current
        x=Session(c,s,r['t'],home)
        x.info=json.loads(r['info'])
        f=x.focus()
        p=a.project or (f['p'] if f else home)
        if p not in (home,TOOLS):raise SystemExit('项目分区不符')
        k=a.topic or (f['k'] if f and f['p']==p else '')
        if a.command=='session-select':
            selected_id=a.arg
            if selected_id=='new':
                if not a.reason or not safe(a.reason):raise SystemExit('需要中性主题名')
                k=digest(p,t,a.reason)[:12]
                c.execute('insert or ignore into yx_topics values(?,?,?,?,?,?)',(s,p,k,neutral(a.reason),pack(sorted(signals(a.reason))),t))
            else:k=selected_id
            if not one(c,'select 1 from yx_topics where s=? and p=? and k=?',s,p,k):raise SystemExit('无效候选')
            x.choose(p,k)
            c.execute('update yx_topics set last=? where s=? and p=? and k=?',(t,s,p,k))
            if not any(i['k']==k and i['p']==p for i in x.info['routes']):
                x.info['routes'].append(dict(p=p,k=k,action='selected'))
            x.info['selected']=k
            x.save()
            out({'selected':k,'project':p})
            return
        if not k or not one(c,'select 1 from yx_topics where s=? and p=? and k=?',s,p,k):
            if not read:raise SystemExit('主题不属于当前分区')
            out({'candidates':x.info['candidates']});return
        if read:
            if x.info['candidates'] and not x.info.get('selected') and not a.topic:
                out({'candidates':x.info['candidates']});return
            x.watch(p,k,True)
            out(dict(project=p,topic=k,items=x.notes[a.offset:a.offset+a.limit],total=len(x.notes)))
            return
        kind=a.arg
        if kind not in ('decision','withdraw','implementation','verification','review','invalidate'):raise SystemExit('未知证据类型')
        if not all(safe(v) and len(v)<=220 for v in (a.scope,a.reason,a.proof)):raise SystemExit('需要范围、简述和证据')
        if kind in ('decision','withdraw') and a.proof not in pending_prompt(s,t):
            raise SystemExit('决策需要当前用户原文证据')
        x.topic=k
        changed=[]
        if a.section:
            gid,key=a.section.split('/',1)
            g=one(c,"select * from guides where id=? and project=? and state='published'",gid,p)
            sec=next((i for i in json.loads(g['body']) if i['key']==key),None) if g else None
            if not sec:raise SystemExit('无效章节')
            x.guard(g,sec)
        for row in c.execute('select * from yx_chapter where s=? and p=?',(s,p)).fetchall():
            ref=row['g']+'/'+row['k']
            if a.section and ref!=a.section:continue
            if not a.section and not (a.scope=='topic' and k in json.loads(row['topics']) or a.scope in row['refs'] or a.scope==ref):continue
            ident=(s,p,row['g'],row['k'])
            holds=json.loads(row['holds'])
            if kind=='review':
                if not a.section or not a.full_review or x.checked[ident][2] or a.proof!=row['stamp'][:16]:
                    raise SystemExit('需要完整章节、当前指纹、全章复核和所有依据通过')
                c.execute("update yx_chapter set holds='{}',notified='',seen='' where s=? and p=? and g=? and k=?",ident)
            else:
                reason={'decision':'设计决策变化','withdraw':'用户撤回决定','implementation':'实现变化','verification':'验证条件变化','invalidate':'待复核'}[kind]
                holds[kind+':'+a.scope]=reason
                c.execute('update yx_chapter set holds=? where s=? and p=? and g=? and k=?',(pack(holds),*ident))
            changed.append([ref,row['stamp'][:16]])
        x.evidence(p,k,kind,a.scope if kind in ('decision','withdraw') else a.section or a.scope,neutral(a.reason),a.proof)
        out({'kind':kind,'topic':k,'affected':changed,'state':'复核通过' if kind=='review' else '已登记，受影响章节暂停'})

