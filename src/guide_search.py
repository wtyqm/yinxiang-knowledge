from guide_store import *
import dialog
from knowledge_terms import analyse, lexicon, contains
# Conversational search only. The catalog and CLI retain Query.tier semantics.
SCHEDULE=('定时任务','定时维护','调度周期','调度开关','下次执行时间','执行周期','调度时间','定时执行','执行频率','运行频率','多久跑一次','多久执行一次','多久运行一次','多久一次','计划任务')
AUX=('codex','面板','界面','窗口','页面')
SYMBOL=re.compile(r'[A-Za-z_][A-Za-z_0-9]*(?:(?:\.|::|:)[A-Za-z_0-9]+)*')
def identifiers(text):
    names={}
    for m in SYMBOL.finditer(text):
        name=m.group()
        before,after=text[:m.start()],text[m.end():]
        explicit=(re.search(r'(?:函数名?|方法名?|配置(?:项|字段|键)|字段|参数名)\s*[为是叫：:]?\s*[\x60“「"]?$',before)
                  or re.match(r'^[\x60”」"]?\s*(?:[（(]|(?:这个|该)?(?:函数|方法|配置项|字段))',after))
        if name.casefold()=='codex' and not explicit:continue
        if (explicit or '::' in name or ':' in name or ('.' in name and not re.search(r'\.(?:py|js|lua|ps1|cpp|md|json|txt)$',name,re.I))
                or re.search(r'[a-z][A-Z]|[A-Za-z]_[A-Za-z]',name)):
            names[name]=None
    return tuple(names)

GENERIC={'状态','待处理','处理','当前','这个','那个','怎么办','管理','提供','功能','模块','模块名','页面','界面','目录','浏览','筛选','选择','定位','设计','合并','方便','操作','相关','说明','介绍','查找','帮我','查询','一下','支持','使用','显示','结构','游戏','逻辑'}
# Treat the two product concepts as phrases, not a bag of common UI verbs.
PAGE_TERMS={'模块管理':('模块管理','模块概览','管理模块','编辑模块','模块设置'),
            '知识目录':('知识目录','知识列表','目录页面','目录筛选')}
PAGE_ACTIONS={'模块管理':re.compile('配置|编辑|新增|启[停用]|禁用|开关|预览|更新|维护|设置|暂停|删除'),
              '知识目录':re.compile('选择|查看|筛选|搜索|查找|浏览|定位|展示|打开|查阅|检索|限定|阅读|切换')}
def page_topics(text):
    return [k for k,terms in PAGE_TERMS.items() if any(t in text for t in terms)]

def page_sentences(section,pages):
    """Select evidence from the same sentence or its own unambiguous heading."""
    headings=page_topics(section['heading'])
    evidence={}
    for line in re.split(r'(?<=[。！？；])|\n+',clean(section['body'])):
        line=line.strip()
        if not line:continue
        for page in pages:
            if page in evidence:continue
            hits=[line.find(t) for t in PAGE_TERMS[page] if t in line]
            if not hits and (headings!=[page] or page_topics(line)):continue
            anchor=min(hits) if hits else 0
            actions=PAGE_ACTIONS[page]
            # A mention in a list of page names is not functional evidence.
            part=line[max(0,anchor-36):anchor+100]
            if not actions.search(part):continue
            if any(t in part for k in PAGE_TERMS if k!=page for t in PAGE_TERMS[k]):
                own=part.split('，')
                if not any(actions.search(z) and any(t in z for t in PAGE_TERMS[page])
                           and not any(t in z for k in PAGE_TERMS if k!=page for t in PAGE_TERMS[k]) for z in own):continue
            evidence[page]=part
    return evidence

def catalog_controls(c,g,s):
    # A changed UI invalidates the old prose. Only describe current literal
    # controls from a referenced, enabled first-party catalog implementation.
    if g['project']!='AgentTools':return {}
    ref=one(c,"""select 1 from guide_refs r join guide_parts b on b.m=? and b.id=r.part
        join guide_modules m on m.id=b.m and m.project=?
        where r.id=? and r.section=? and b.loc='guides.js#catalogMount' and b.kind='code'
        and json_extract(m.settings,'$.enabled')=1
        and exists(select 1 from json_each(m.settings,'$.roots') where value='guides.js')""",
        g['m'],g['project'],g['id'],s['key'])
    if not ref:return {}
    try:
        path=HERE/'guides.js'
        if path.is_symlink() or path.resolve().parent!=HERE or path.stat().st_size>4000000:return {}
        js=path.read_text(encoding='utf-8-sig')
    except (OSError,UnicodeError):return {}
    def function(name):
        match=re.search(r'(?ms)^function '+name+r'\([^)]*\)\s*\{(.*?)^\}',js)
        return match[1] if match else ''
    shell=function('catalogShell')
    mount=function('catalogMount')
    row=function('catalogRow')
    if not shell or 'catalogMount(v)' not in js or 'catalogShell()' not in js or 'catalogRow(' not in mount:return {}
    # Extract only bounded UI labels. Never pass arbitrary JS, paths or
    # document data into a prompt, and fail closed if the layout changes.
    labels=re.findall(r'(?:placeholder="|<option value="current">|<button data-view="(?:docs|modules)">|<label><input id="gfull" type="checkbox">)([\u4e00-\u9fff、]{2,22})',shell)
    labels+=re.findall(r"gbtn\('read',d\.id,'([\u4e00-\u9fff]{2,16})'\)",row)
    labels=list(dict.fromkeys(v for v in labels if safe(v)))
    if not any('搜索' in v for v in labels) or not any('筛选' in v for v in labels):return {}
    return {'知识目录':'知识目录（现行 guides.js）可用操作和视图包括'+'、'.join(labels)+'。'}

def page_matches(c,p,pages,aux,trace):
    import diagnostics as dg
    matches=[]
    cache={}
    excluded=False
    for g in c.execute("""select g.* from guides g join guide_modules m on m.id=g.m and m.project=g.project
         where g.project=? and g.state='published' and json_extract(m.settings,'$.enabled')=1""",(p,)):
        for s in json.loads(g['body']):
            facts=page_sentences(s,pages)
            if not facts:continue
            changed=stale(c,g,s,cache)
            if changed and dialog.active:
                excluded=True
                continue
            if changed:
                controls=catalog_controls(c,g,s) if '知识目录' in facts else {}
                if not controls:
                    excluded=True
                    continue
                facts=controls
            score=10*len(facts)+sum(any(w in v for v in facts.values()) for w in aux)
            matches.append((score,g,dict(s,_facts=facts,_pages=pages,_changed=changed)))
    if excluded:trace['note']='已跳过来源变化的旧正文'
    if not matches:trace['note']='没有可核实的页面职责说明'+('，相关来源已变化' if excluded else '')
    return sorted(matches,key=lambda row:(-row[0],row[1]['id'],row[2]['key']))

def page_context(c,p,sid,shadow,limit,writes,matches,start):
    import diagnostics as dg
    trace=dg.latest_trace()
    missing=set(matches[0][2]['_pages'])
    sent=set()
    available=set()
    levels=Counter()
    lines=[]
    for score,g,s in matches:
        key=g['id']
        if key not in available:dg.candidate(key,g['version'],'匹配',(),score)
        available.add(key)
    for score,g,s in matches:
        k,v,lv=g['id'],g['version'],g['level']
        facts=s['_facts']
        chosen=[w for w in facts if w in missing]
        why='职责依据 · '+'、'.join(facts)
        if not chosen:
            dg.trace_item(trace,g,s,why,'已有相同主题依据')
            continue
        source=bool(s['_changed'])
        txt=' '.join(dict.fromkeys(facts[w] for w in chosen))
        if source:
            why+=' · 已核对当前界面源码，旧正文未引用'
            txt='依据已变化，仅引用当前界面。'+txt
        state='controls:'+digest(txt) if source else ''
        line=f"[{p}][L{lv} {k} · {s['key']}] {g['title']} / {s['heading']} · {txt}"
        if k not in sent and levels[lv]>=lv:result='层级限额'
        elif (dialog.active.seen(g,s) if dialog.active else one(c,'select 1 from guide_seen where sid=? and id=? and section=? and v=? and state=?',sid,k,s['key'],v,state)):result='同会话已返回'
        elif sum(map(len,lines))+len(lines)+len(line)>limit:result='篇幅限制'
        elif shadow:result='影子模式'
        else:
            result='已返回当前控件' if source else '已返回'
            if k not in sent:levels[lv]+=1
            sent.add(k);missing.difference_update(chosen)
            dg.candidate(k,v,'返回',(),score)
            lines.append(line)
            seen=(sid,k,s['key'],v,state,now())
            hit=(now(),p,k,s['heading'],'当前控件' if source else '摘要',int((time.monotonic()-start)*1000),len(line))
            def record(seen=seen,hit=hit):
                c.execute('replace into guide_seen values(?,?,?,?,?,?)',seen)
                c.execute('insert into guide_hits values(?,?,?,?,?,?,?)',hit)
            if dialog.active:dialog.active.record(g,s,hit)
            elif writes is None:record()
            else:writes.append(record)
        dg.trace_item(trace,g,s,why,result)
    if missing and trace is not None:
        trace['note']='本轮未返回职责说明　'+'、'.join(sorted(missing))
    if writes is None:c.commit()
    return lines


def auto_terms(text,words,p):
    required=identifiers(text)
    rest=SYMBOL.sub(lambda m:' ' if m[0] in required else m[0],text)
    pages=page_topics(rest) if p=='AgentTools' else []
    if pages:
        return pages,[w for w in ('筛选','浏览','定位','合并','搜索') if w in rest],required
    schedule=any(x in rest for x in SCHEDULE)
    if schedule:
        rest=re.sub('|'.join(SCHEDULE),' ',rest)
    aux=[w for w in AUX if contains(rest.casefold(),w) and w not in words]
    if aux:
        rest=re.sub('|'.join(r'(?<![a-z0-9_])codex(?![a-z0-9_])' if w=='codex' else w for w in aux),' ',rest,flags=re.I)
    rest=re.sub(r'知识提炼',' 提炼 ',rest)
    rest=re.sub(r'(?:在哪(?:里)?看|哪(?:里)?看|里?看不到|在哪(?:里)?|如何查|是多少|这[个项条]|为什么|怎么|什么时间|什么时候|找不到|没看到|哪儿)',' ',rest)
    if p=='AgentTools' and '指定收录' in rest and not required:
        return ['收录'],['指定收录','会话'],required
    rest=rest.replace('移动机制',' 移动 ')
    terms=analyse(rest,words).keys
    if p=='AgentTools' and (required or schedule or any(w not in ('印象笔记','知识库') for w in terms)):
        terms=tuple(w for w in terms if w not in ('印象笔记','知识库'))
    keys=[w for w in terms if len(w)>1 and w not in ('字段','配置项','方法','函数','函数名','参数名')]
    aux.extend(k for k in keys if k in GENERIC)
    keys=[k for k in keys if k not in GENERIC]
    if schedule:keys.append('定时任务')
    # A bare scheduling question must not select a maintenance article on a UI hint.
    if p=='AgentTools' and schedule and set(keys)<={'定时任务','任务'} and not required and not re.search('提炼|知识库|知识中心|印象笔记',text):
        keys=[]
    return list(dict.fromkeys(keys)),aux,required

def symbol_re(name):
    return re.compile(r'(?<![a-zA-Z0-9_.])(?<![a-zA-Z0-9_:]:)'+re.escape(name)+r'(?![a-zA-Z0-9_]|(?:\.|:|::)[a-zA-Z0-9_])')

def supporting_text(body,anchors):
    if len(body)<=285 or not anchors:return brief(body,285)
    # Prefer a complete sentence containing the strongest local evidence.
    folded=body.casefold()
    pos=anchors[0] if isinstance(anchors[0],int) else next((folded.find(k.casefold()) for k in anchors if k and k.casefold() in folded),-1)
    if pos<215:return brief(body,285)
    start=max(body.rfind(ch,0,pos) for ch in '。\n！？')+1
    if pos-start>180:start=pos-90
    return ('…' if start else '')+brief(body[start:],284)

def auto_matches(c,p,text,words,hints,broad):
    import diagnostics as dg
    keys,aux,required=auto_terms(text,words,p)
    pages=page_topics(text) if p=='AgentTools' else []
    trace=dg.lookup_trace(p,keys,aux,required,words|set(pages))
    if pages and not required:
        return page_matches(c,p,pages,aux,trace)
    if not keys and not required:
        trace['note']='缺少明确主题'
        return []
    patterns={n:symbol_re(n) for n in required}
    related={n:[w.casefold() for w in re.split(r'[._:]|(?=[A-Z])',n)[-2:] if len(w)>=4] for n in required}
    variants={k:SCHEDULE if k=='定时任务' else (k,) for k in keys}
    def evidence(field):
        hits={}
        for k,vs in variants.items():
            for x in vs:
                if contains(field,x):
                    hits[k]=x
                    break
        return hits
    literal=text.strip(' ？?。').casefold()
    out=[]
    rejected=[]
    for g in c.execute("""select g.* from guides g join guide_modules m on g.m=m.id and m.project=g.project
        where g.project=? and g.state='published' and json_extract(m.settings,'$.enabled')=1""",(p,)):
        title,tags,summary=[g[x].casefold() for x in ('title','terms','summary')]
        shared={'标题':evidence(title),'标签':evidence(tags)}
        topic=set(shared['标题'])|set(shared['标签'])
        abstract=evidence(summary)
        best=reject=None
        for part in json.loads(g['body']):
            head=part['heading'].casefold()
            if keys==['收录'] and re.search('指定会话|会话内容',head):
                head+=' 收录'
            body=part['body'].casefold()
            heading,content=evidence(head),evidence(body)
            local=set(heading)|set(content)
            covered=topic|local
            fields={**shared,'章节标题':heading,'正文':content}
            # Tags belong to the whole article. They cannot prove that a
            # particular section describes a requested symbol.
            original=part['heading']+'\n'+part['body']
            if getattr(dialog.active,'worker_only',False) and not re.search(r'agent\.py|login\.ps1|后台进程|后台服务|守护进程|巡检|检查后台|进程恢复|watchdog',original,re.I):
                continue
            missing=[n for n,r in patterns.items() if not r.search(original) and not r.search(g['title'])]
            exact=len(patterns)-len(missing)
            if missing:
                near=next((n for n in missing if n.casefold() in head or n.casefold() in body or
                    n.casefold() in title or n.casefold() in tags or any(w in body for w in related[n])),None)
                strength=exact*8+bool(near)*4+len(covered)+len(local)
                if strength and (reject is None or strength>reject[0]):
                    reject=(strength,part,'未命中指定标识符')
                continue
            all_keys=bool(keys) and len(covered)==len(keys)
            summary_only=len(keys)==1 and len(abstract)==1 and not covered
            partial=(len(covered)>=2 and bool((topic|set(heading)) and local)
                     and any(a!=b for a in topic|set(heading) for b in local))
            # Don't satisfy a request about one subject with a section
            # showing only the generic scheduling intent.
            if '定时任务' in keys and len(keys)>1 and not (('定时任务' in local and covered-{'定时任务'})
                     or ('定时任务' in topic and local-{'定时任务'})):
                partial=all_keys=False
            if not (exact or all_keys or partial or summary_only):
                if covered and (not reject or len(covered)>reject[0]):
                    reject=(len(covered),part,'相关依据不足')
                continue
            if keys==['收录'] and not exact and not re.search('收录|指定会话|会话内容',head):continue
            if '移动' in keys and not exact:
                if '移动' not in title+head+tags:continue
                if set(keys)<={'角色','移动','切换'} and '移动' not in title and g['m']!='movement':continue
            if summary_only and not exact:fields={'摘要':abstract}
            phrase=bool(literal and any(contains(f,literal) for f in (title,tags,head,body)))
            topic_focus=bool((topic|set(heading))-{'定时任务'})
            intent='定时任务' in local
            # No term-frequency bonus. A focused section must beat an
            # overview that repeats the same vocabulary without explaining it.
            score=(100+int(all_keys)*85+int(phrase)*75+int(topic_focus)*85
                   +int(intent)*70+int(bool(heading))*36+int(bool(shared['标题']))*24
                   +int(bool(topic))*18+min(5,len(covered))*11+min(5,len(local))*12
                   +int(g['level']==(1 if broad else 2))*14+int(bool(exact))*150
                   +int(any(contains(head,k) for k in hints))*2
                   +int(any(contains(head+' '+body,k) for k in aux))*3)
            if keys==['收录'] and re.search('收录|指定会话|会话内容',head):
                if '会话内容' in head and not re.search('待处理|进度|失败|重试|没.*变化',text):score+=140
                if re.search('待处理|进度|失败|重试|没.*变化|状态|一直',text) and re.search('进度|结果|失败|重试|排队',head):score+=120
                elif '指定收录' in head:score+=65
            if '后退' in text and '后退' in head and 'enabled' in body:score+=24
            if summary_only and not exact:score=70
            if exact:score+=40*int(all(r.search(original) for r in patterns.values()))
            if best is None or score>best[0]:
                way='标识符精确匹配' if exact else '完整短语' if phrase else '部分匹配' if not all_keys else '核心词匹配'
                locations=[name for name,hits in fields.items() if hits]
                if exact:locations+=['章节' if all(r.search(original) for r in patterns.values()) else '标题']
                if intent and '定时任务' not in head+body:way+='（调度同义表达）'
                anchors=([content.get('定时任务')] if intent else [])+list(content.values())
                if exact:
                    anchors=[m.start() for r in patterns.values() if (m:=r.search(part['body']))]
                best=(score,g,dict(part,_why=way+' · '+'、'.join(dict.fromkeys(locations)),_anchors=anchors,
                                   _indexed=bool(topic or heading or exact)))
        if best:out.append(best)
        elif reject:rejected.append((reject[0],g,reject[1],reject[2]))
    out.sort(key=lambda x:(-x[0],x[1]['id']))
    if any(s['_indexed'] for _,_,s in out):
        rejected.extend((1,g,s,'仅正文或摘要提及') for _,g,s in out if not s['_indexed'])
        out=[row for row in out if row[2]['_indexed']]
    for _,g,s,reason in sorted(rejected,key=lambda x:-x[0])[:3]:
        dg.trace_item(trace,g,s,reason,'相关候选')
    if not out and not rejected:trace['note']='无符合条件的章节'
    return out


def matched(c,p,q,original=None):
    import diagnostics as dg
    raw=q if original is None else original
    if not safe(raw) or not safe(q):return []
    words=lexicon(c,p)
    # A project question about a missed lookup describes two independent
    # requests. Require the user's own defect signal on the tools side.
    intent=raw.strip() if original is not None else raw.split('## My request:')[-1].strip()
    if original is not None and p=='AgentTools' and q!=raw and not page_topics(intent):
        if not re.search(r'[a-zA-Z_][a-zA-Z_0-9]{2,}',intent) and re.search('(?:未能?|没有|无法|没)(?:自动)?(?:检索|召回|命中)|漏检|(?:检索|召回)(?:不到|失败|不准|异常)',intent):
            intent='检索'
        elif re.fullmatch(r'(?:请问|这个|如何|怎么|优化|知识库|的|检索机制|检索|实现|？|[ ?])+',intent) and '检索' in intent:
            intent='检索'
    query=analyse(intent[:3000],words)
    dg.searched(query.labels)
    if p=='AgentTools' and any(w not in ('印象笔记','知识库') for w in query.keys):
        query.keys=tuple(w for w in query.keys if w not in ('印象笔记','知识库'))
    # Route hints only break ties. The user must supply the matching evidence.
    hints=analyse(q[len(raw):],words).keys if original is not None else ()
    broad=bool(re.search('架构|整体|全局|全貌|分工|模块关系|生命周期|系统概述',raw))
    if original is not None:
        return auto_matches(c,p,intent,words,hints,broad)
    if not query.keys or all(len(k)<2 for k in query.keys):return []
    out=[]
    for g in c.execute("""select g.* from guides g join guide_modules m on g.m=m.id and m.project=g.project
        where g.project=? and g.state='published' and json_extract(m.settings,'$.enabled')=1""",(p,)):
        title=g['title'].casefold()
        tags=g['terms'].casefold()
        summary=g['summary'].casefold()
        # Never pool unrelated sections or satisfy a query through word frequency.
        shared=[query.tier(x) for x in (title,tags,summary)]
        best=None
        for part in json.loads(g['body']):
            head=part['heading'].casefold()
            body=part['body'].casefold()
            ranks=[shared[0],shared[1],query.tier(head),shared[2],query.tier(body)]
            if not any(ranks):continue
            # Field specificity precedes level preference. Each key scores once.
            tier=max(ranks)
            field=max(w for w,r in zip((5,4,4,2,1),ranks) if r==tier)
            focus=sum(3 if contains(head,k) else int(contains(body,k)) for k in query.keys)
            if '后退' in raw and '后退' in head and 'enabled' in body:focus+=6
            prefer=int(g['level']==(1 if broad else 2))
            hint=int(any(contains(head,k) for k in hints))
            score=tier*1000+field*100+min(focus,20)*4+prefer*2+hint
            if best is None or score>best[0]:best=(score,g,part)
        if best:out.append(best)
    out.sort(key=lambda x:(-x[0],x[1]['id']))
    # Do not fill spare slots with incidental body or summary mentions when
    # the same concept is directly indexed by a title, tag or section title.
    if any(score%1000>=500 for score,_,_ in out):
        out=[row for row in out if row[0]%1000>=500 or
             any(query.tier(tag) for tag in row[1]['terms'].split())]
    elif any(score%1000>=400 for score,_,_ in out):
        out=[row for row in out if row[0]%1000>=400]
    return out
def stale(c,g,s,cache):
 if dialog.active:return dialog.active.guard(g,s)
 from guide_maintenance import check
 return check(c,g,s,cache)
def context(c,p,q,sid,shadow=False,limit=1370,original=None,writes=None):
 import diagnostics as dg
 start=time.monotonic();lines=[];count=Counter();cache={}
 best=0
 matches=matched(c,p,q,original)
 if matches and matches[0][2].get('_pages'):
  return page_context(c,p,sid,shadow,limit,writes,matches,start)
 for score,g,s in matches:
  dg.candidate(g['id'],g['version'],'匹配',(),score)
  def explain(result):
   if original is not None:dg.trace_item(dg.latest_trace(),g,s,s.get('_why',''),result)
  if best and score<best*.28:
   explain('相对分数低');continue
  best=max(score,best)
  k=g['id'];v=g['version'];lv=g['level']
  if count[lv]>=lv:
   explain('层级限额');continue
  changed=stale(c,g,s,cache)
  if changed and dialog.active:
   explain('整章暂停 · '+changed);continue
  if (dialog.active.seen(g,s) if dialog.active else one(c,'select 1 from guide_seen where sid=? and id=? and section=? and v=? and state=?',sid,k,s['key'],v,changed)):
   explain('同会话已返回');continue
  txt=('依据已变化，请直接核对本地 '+changed+'，暂停引用旧结论。') if changed else supporting_text(s['body'],s.get('_anchors'))
  line=f"[{p}][L{lv} {k} · {s['key']}] {g['title']} / {s['heading']} · {datetime.date.fromtimestamp(g['stamp'])} "+txt
  if sum(map(len,lines))+len(line)+len(lines)>limit:
   explain('篇幅限制');continue
  count[lv]+=1
  dg.candidate(k,v,'影子' if shadow else '返回',(),score)
  explain('影子模式' if shadow else '来源变化，仅返回核对提示' if changed else '已返回')
  if not shadow:
   lines.append(line)
   seen=(sid,k,s['key'],v,changed,now())
   hit=(now(),p,k,s['heading'],'需核对' if changed else '摘要',int((time.monotonic()-start)*1000),len(line))
   def record(seen=seen,hit=hit):
    c.execute('replace into guide_seen values(?,?,?,?,?,?)',seen)
    c.execute('insert into guide_hits values(?,?,?,?,?,?,?)',hit)
   if dialog.active:dialog.active.record(g,s,hit)
   elif writes is None:record()
   else:writes.append(record)
 if writes is None:c.commit()
 return lines
def catalog(c,a):
 import diagnostics as dg
 p=a.project;cmd=a.command
 if cmd in ('card','review','decisions'):out([]);return
 if cmd=='search':
  for _,g,s in matched(c,p,a.arg)[:a.limit]:
   reason=stale(c,g,s,{})
   out(dict(id=g['id'],section=s['key'],version=g['version'],title='' if reason else g['title'],heading='' if reason else s['heading'],check=reason))
  return
 if cmd=='check':out({'L3':'paused','guides':True});return
 for g in c.execute("select * from guides where project=? and state='published' order by m,level,title",(p,)):
  if a.arg and a.arg not in (g['m'],g['id']):continue
  d={k:g[k] for k in ('id','level','title','version','summary')}
  if any(stale(c,g,s,{}) for s in json.loads(g['body'])):
   d['summary']='部分章节暂停，请核对当前依据。'
   d['title']=g['id']
  if cmd=='topic':
   if a.arg!=g['id']:continue
   d['body']=json.loads(g['body']);cache={}
   for s in d['body']:
    changed=stale(c,g,s,cache)
    if changed:
     s['heading']='已暂停'
     s['body']='来源变化，暂停引用：'+changed
     d.pop('summary',None)
     if dialog.active:s['fingerprint']=dialog.active.checked[dialog.active.s,p,g['id'],s['key']][0][:16]
    elif dialog.active:
     x=dialog.active
     c.execute('update yx_chapter set seen=stamp where s=? and p=? and g=? and k=?',(x.s,p,g['id'],s['key']))
    s['refs']=[r[0] for r in c.execute('select loc from guide_parts where m=? and id in (select part from guide_refs where id=? and section=?)',(g['m'],g['id'],s['key']))]
   if any(cache.values()) and any('暂停引用' in z['body'] for z in d['body']):d.pop('summary',None)
   dg.opened(p,cmd,g['id'],str(g['version']),'正文')
   with c:c.execute('insert into guide_hits values(?,?,?,?,?,?,?)',(now(),p,g['id'],'全部','展开',0,len(pack(d))))
  out(d)
