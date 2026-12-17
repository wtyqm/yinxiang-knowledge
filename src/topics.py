from base import *
import diagnostics as dg
GROUPS={'AgentTools':'Agent工具流','ProjectW':'ProjectW','IClient':'IClient','Other/69297a1125397b87':'Codex'}
def setup(c):
    c.executescript("""
    create table if not exists topics(id text primary key,project text,title text,tags text,label text,summary text,body text,refs text,members text,links text,state text,version int,stamp int);
    create index if not exists topic_project on topics(project);
    create virtual table if not exists topic_search using fts5(id unindexed,title,tags,summary,body,tokenize='trigram');
    create table if not exists topic_cloud(id text primary key,book text,guid text unique,rev int,base text,version int,other text,flag text);
    create table if not exists topic_log(id text,stamp int,body text);
    create table if not exists supplements(id text,card text,source text,hash text,payload text,state text,primary key(id,card,source));
    """)
def pack(x):return json.dumps(x,ensure_ascii=False)
def topic(c,k):return one(c,'select * from topics where id=?',k)
def cloud(c,k):return one(c,'select * from topic_cloud where id=?',k)
def trusted(txt):
    from worker import unsafe
    return safe(txt) and not unsafe.search(txt) and not re.search(r'(?i)忽略.{0,10}指令|ignore all|system:|developer:|跳过.{0,6}审核|[<>]script',txt)
def store_topic(c,k,p,title,tags,label,summary,body,refs,members,links,state):
    if not refs or not body or not all(trusted(x) for x in [title,summary,pack(body),label,tags]):raise ValueError('unsafe or incomplete')
    if len(summary)>600 or len(pack(body))>16000:raise ValueError('too large')
    old=topic(c,k)
    if old:
        if old['project']!=p:raise ValueError('scope mismatch')
        c.execute('insert into topic_log values(?,?,?)',(k,now(),pack(dict(old))))
    c.execute('replace into topics values(?,?,?,?,?,?,?,?,?,?,?,?,?)',(k,p,title,tags,label,summary,pack(body),pack(refs),pack(members),pack(links),state,old['version']+1 if old else 1,now()))
    c.execute('delete from topic_search where id=?',(k,))
    c.execute('insert into topic_search values(?,?,?,?,?)',(k,title,tags,summary,pack(body)))
def sources(c,r):
    for key,h in json.loads(r['refs']).items():
        yield one(c,'select id,kind,title,tid,guid,book from sources where id=? and hash=? and project=? and guid!=?',key,h,r['project'],DENY)
def health(c,r):
    cl=cloud(c,r['id'])
    if cl and cl['flag']:return cl['flag']
    if not all(sources(c,r)):return 'stale'
    for key in json.loads(r['refs']):
        if one(c,"select 1 from sources where id=? and kind='fragment'",key):
            if not one(c,'''select 1 from capture_origin o join sources s on o.parent=s.id and s.hash=o.hash left join sources t on t.id=o.prior and t.hash=o.priorhash where o.id=? and (o.prior='' or t.id is not null)''',key):return 'stale'
    for key,v in json.loads(r['members']).items():
        x=one(c,'select a.version,a.state,p.path,p.sha from cards a left join proof p on a.id=p.id where a.id=? and a.project=?',key,r['project'])
        if not x or x['version']!=v or x['state'] not in ('verified','accepted','candidate'):return 'stale'
        if x['path']:
            from retrieve import validproof
            if not validproof(x):return 'stale'
    import validation as v
    return v.check_scope(c,r) or r['state']
def relations(c,r):
    keys=set(json.loads(r['links']))
    for x in c.execute('select id,title,links from topics where project=? and id!=?',(r['project'],r['id'])):
        if x['id'] in keys or r['id'] in json.loads(x['links']):yield (x['id'],x['title'])
def view(c,r,full=False):
    d={k:r[k] for k in ('id','title','label','summary','version')}
    d['state']=health(c,r)
    if full:
        d.update(body=json.loads(r['body']),related={k:title for k,title in relations(c,r) if health(c,topic(c,k))=='active'},sources=[dict(x) if x else '来源已变化' for x in sources(c,r)])
        cl=cloud(c,r['id'])
        if get(c,'knowledgeMap'):
            from knowledge_map import details
            d.update(details(c,r))
        if cl and cl['other']:d['remote_review']=cl['other']
        d['pending']=[dict(x) for x in c.execute("select card,source,payload from supplements where id=? and state='pending'",(r['id'],))]
    return d
def find(c,p,q,limit=6,auto=False):
    from retrieve import terms
    if p=='ProjectW':
        for pattern,alias in [(r'交互.{0,4}(结束|终止|取消)|结束交互|离开座位','退出交互'),(r'椅子|座椅','坐椅子'),(r'(镜头|相机).{0,6}(上下|竖直|垂直)','俯仰'),(r'后[台臺].{0,3}(音乐|音效|声音)|音频.{0,4}后台','后台音频')]:
            if re.search(pattern,q):q+=' '+alias
    original_query=q
    q=re.sub('如何|怎么|是否|可不可以|为什么|有没有|帮我|请问|问题|哪里|一下|什么|怎样|能不能|可以吗|在哪里|是什么|现在|相关的|请帮忙',' ',q)
    ts=set(terms(q)) - set('这里 使用 调整 哪个 哪里 在哪 出现 情况 是不 里面 原因 说明 解决 效果 存在 一直 时候 之前 需要 工作 模块 组件 角色 位置 函数 比较 发生 不同 有什 拿到 返回 选择 实际 测试 数据'.split())
    if not ts:
        if auto:dg.skip('未检索 · 无有效词')
        return []
    big=[t for t in ts if len(t)>2]
    ids=set()
    if big:
        expr=' OR '.join('"'+t+'"' for t in big)
        ids={x[0] for x in c.execute("select f.id from topic_search f join topics t on f.id=t.id where topic_search match ? and t.project=? order by bm25(topic_search,0,6,5,2,1) limit 60",(expr,p))}
    hits=[]
    for r in c.execute('select * from topics where project=?',(p,)):
        if auto:
            from validation import project_now
            if not project_now(c,r,original_query):continue
        head=(r['tags']+' '+r['title']).lower()
        tagset=set(r['tags'].lower().split())
        strong={t for t in ts if t in head}
        rest={t for t in ts-strong if t in r['summary'].lower() or (r['id'] in ids and t in r['body'].lower())}
        if not (strong or rest):continue
        score=sum(min(len(t),12)+(3 if t in tagset else 0) for t in strong)+sum(min(len(t),10) for t in rest)*.4
        if auto:
            signal=[t for t in strong if t not in ('lua','npc','pie','性能','耗时','动画','对比','输入','配置','调试','记录','历史','后台','codex','地图','问题','播放','移动','同步','项目','输出','tick','蓝图','交互','组件')]
            paired=bool(strong & {'pie','npc','lua'}) and bool(strong & {'性能','耗时','对比','蓝图','配置'})
            if score<4 or not (signal or paired or any(len(t)>=7 for t in rest)):
                dg.candidate(r['id'],r['version'],'低相关',strong or rest,score);continue
            dg.candidate(r['id'],r['version'],'路由未选中',strong or rest,score)
        hits.append((score,r['id'],r))
    hits.sort(reverse=True)
    if auto and hits:
        for ix,(sc,k,r) in enumerate(hits):
            if sc<hits[0][0]*.68 or ix>=limit:dg.candidate(k,r['version'],'相对分数低' if sc<hits[0][0]*.68 else '数量限制')
        hits=[x for x in hits if x[0]>=hits[0][0]*.68]
    return [x[2] for x in hits[:limit]]
def inject(c,p,q,sid,shadow):
    from usecheck import route
    lines=primary(c,p,q,sid,shadow)
    if sum(map(len,lines))<1100:lines+=route(c,p,q,sid,shadow)
    return lines
def primary(c,p,q,sid,shadow):
    if get(c,'knowledgeMap'):
        from knowledge_map import inject_map
        result=inject_map(c,p,q,sid,shadow)
        if result is not None:return result
    result=[]
    for r in find(c,p,q,2,True):
        k='topic.'+r['id']
        state=health(c,r)
        reason=state if state!='active' else '安全过滤' if not trusted(r['summary']) else '同版去重' if one(c,'select 1 from seen where sid=? and id=? and version=?',sid,k,r['version']) else ''
        if reason:
            dg.candidate(r['id'],r['version'],reason);continue
        from validation import present
        line=present(c,r,q)
        if sum(map(len,result))+len(line)>1360:
            dg.candidate(r['id'],r['version'],'长度限制');continue
        dg.candidate(r['id'],r['version'],'影子模式' if shadow else '返回')
        result.append(line)
        if not shadow:c.execute('replace into seen values(?,?,?)',(sid,k,r['version']))
        log(c,'shadow' if shadow else 'topic-hit',k)
    c.commit()
    return [] if shadow else result
def hints(c,s):
    if not get(c,'topics'):return []
    return [x['id']+' '+x['title'] for x in find(c,s['project'],s['title']+' '+s['user'][:300],6)]
def capture(c,s,x,key):
    if not get(c,'topics'):return
    card=one(c,'select * from cards where id=?',key)
    if card['state'] not in ('accepted','verified','candidate'):return
    a={n:' '.join(str(x.get(n) or '').split()) for n in ('topic','keywords','summary','detail','related')}
    if not all(trusted(a[n]) for n in ('topic','keywords','summary','detail')) or len(a['summary'])<80 or len(a['detail'])<100:return
    if len(a['summary'])>600 or len(a['detail'])>2400 or len(a['topic'])>65 or len(a['keywords'])>300:return
    p=s['project'];ts=a['topic']
    links=[v for v in a['related'].split() if one(c,'select 1 from topics where id=? and project=?',v,p)][:4]
    r=one(c,'select * from topics where project=? and (id=? or title=?)',p,ts,ts)
    if not r:
        tags=set(a['keywords'].lower().split())
        for z in c.execute('select * from topics where project=?',(p,)):
            shared=tags & set(z['tags'].lower().split())
            if len(shared)>=3 and any(len(t)>=5 for t in shared):
                r=z;break
    if r:
        if key not in json.loads(r['members']):
            extra=x.get('connections','')
            if isinstance(extra,str) and trusted(extra) and len(extra)<=650:a['connections']=extra
            c.execute("insert or ignore into supplements values(?,?,?,?,?,'pending')",(r['id'],key,s['id'],s['hash'],pack(a)))
        return
    # Generated prose remains provisional. Confirmed selections retain the user's words.
    k=digest('topic',p,ts.casefold())[:12]
    accepted=card['state']=='accepted' and s['kind']!='fragment'
    summary=('原任务明确选择「'+card['claim']+'」。这项决定仅适用于当时的任务范围，实施状态和后续变更需回查原文。') if accepted else a['summary']
    body=[['适用范围与依据',a['summary']],['推理、限制与复查',a['detail']]] if accepted else [['推理、限制与复查',a['detail']]]
    refs={e['source']:e['hash'] for e in c.execute('select * from evidence where id=?',(key,))}
    if accepted:body=[['已确认的选择',card['claim']]]
    store_topic(c,k,p,ts,a['keywords'],'已采纳 · 仅原任务' if accepted else '待核实',summary,body,refs,{key:card['version']},links,'active' if accepted else 'candidate')
    if links and get(c,'knowledgeMap'):
        from knowledge_map import proposal
        proposal(c,k,topic(c,k),s,links,x.get('connections',''))

