"""Build a project-scoped map on demand. Never use the cloud map as evidence."""
from topics import *
from validation import history,mixed,present
MODULES={
 'architecture':('技术架构','从运行类到 Lua 模块，区分绑定顺序、值传递和引用语义。','技术架构 类映射 模块绑定 蓝图 结构体 绑定机制 luaModule userdata wLua'),
 'interaction':('角色与交互','按接近、挂点、起身和中断四个阶段查找位置与动画问题。','交互 寻路 坐椅子 座椅 角色移动 起身 根运动 动画通知 导航终点 挂点 解绑 Montage NavMesh'),
 'input':('相机与输入','先看手势和控件命中，再核对镜头旋转与视角。','镜头 相机 输入系统 触摸 控件 命中 视角 俯仰 摄像机 手势'),
 'performance':('性能分析','先统一采样环境，再区分事件名、注册点、执行耗时和等待。','性能 打点 耗时 帧率 采样 PBCII Insights 定时器 TimerListTick TraceServices'),
 'platform':('平台与音频','按操作系统检查后台调度、音频会话和引擎状态。','Android iOS 音频 后台播放 通知栏 Wwise 音乐 音效 声音'),
 'gameplay':('游戏业务','分开核对对象创建、场景可见性和地图任务状态。','游戏业务 NPC 头顶 地图图标 任务状态 ECPate 玩法'),
 'workflow':('工具与工作流','查看知识如何产生、复核、同步和进入新会话。','自动备份 印象笔记 知识库 工作流 提炼 知识地图 上下文加载'),
 'other':('其他主题','暂无明确归类。可按标题直接查阅。','')
}
W={'camera':'input','binding':'architecture','timer':'performance','navigation':'interaction',
   'perf':'performance','leave':'interaction','audio':'platform','ios':'platform','struct':'architecture',
   'npc':'gameplay','input':'input','anim':'interaction'}
# Source -> target, navigation guidance. Never promote a reading path to a code dependency.
NOTES={
 ('leave','navigation'):('前后阶段','对照入座时的挂点和朝向，区分起身恢复偏差与接近阶段遗留的偏差。'),
 ('timer','binding'):('排查入口','从注册点继续追踪 Lua 调用时，可先确认运行类实际绑定的模块。'),
 ('perf','timer'):('测量方法','核对采样区间和事件边界。定时器注册行号不能直接说明帧耗时来源。'),
 ('audio','timer'):('对照','区分投递时刻与实际执行时刻，两种调度机制需各自验证。'),
 ('ios','audio'):('平台对照','同为后台播放问题，分别查音频会话和游戏线程调度。'),
 ('struct','binding'):('机制区分','模块绑定解释调用走向，值语义解释修改是否传回原对象。'),
 ('npc','perf'):('排查条件','比较场景负载时核对 NPC 数量和可见性。图标异常另查业务状态。'),
 ('input','camera'):('输入路径','镜头拖动异常时，先区分控件消费触摸和镜头收到增量后的处理。'),
 ('anim','leave'):('时序核对','将动画通知与退出、解绑时间对齐，再判断中断发生在哪个阶段。'),
 ('anim','perf'):('测量方法','区分动画更新、姿势求值和等待，避免把整段耗时归给单一组件。')
}
STATES={'active':'可参考','candidate':'待核实','conflict':'冲突','review':'待复核','unavailable':'不可用','stale':'来源变化'}
DS={'accepted':'已采纳','verified':'已核实','candidate':'待核实','rejected':'已否决','superseded':'已被替代','conflict':'冲突','review':'待复核','stale':'来源变化','unavailable':'不可用'}
TYPES={'依赖','约束','反例','替代','决策依据','冲突','对照','前后阶段'}
def module_for(p,r):
    if p=='ProjectW' and r['id'] in W:return W[r['id']]
    if GROUPS.get(p)=='Codex':return 'workflow'
    title=r['title'].casefold();tags=r['tags'].casefold()
    best=max((sum((4 if a in title else 1 if a in tags else 0)*min(len(a),6) for a in v[2].casefold().split()),m) for m,v in MODULES.items())
    return best[1] if best[0] else 'other'
def proposal(c,k,r,s,links,lines):
    if not isinstance(lines,str):return
    for line in lines.splitlines()[:4]:
        x=[v.strip() for v in line.split('|',2)]
        if len(x)!=3:continue
        dst,kind,quote=x
        if dst not in links or kind not in TYPES or not (8<=len(quote)<=100) or not trusted(quote):continue
        if quote not in s['user'] and quote not in s['answer']:continue
        if not one(c,'select id from topics where project=? and id=?',s['project'],dst):continue
        put(c,'map-edge:'+k+':'+dst,pack([r['version'],kind,quote,s['id'],s['hash']]))
def edge(c,r,dst):
    k=r['id'];kind,why='相关','由原主题关联，具体关系待核实。'
    source='link'
    if r['project']=='ProjectW' and (k,dst) in NOTES:
        kind,why=NOTES[k,dst];source='guide'
    else:
        info=get(c,'map-edge:'+k+':'+dst)
        if info:
            v,t,q,s,h=json.loads(info)
            if v<=r['version'] and t in TYPES and trusted(q) and json.loads(r['refs']).get(s)==h:
                kind=t;why=q;source='suggestion'
        if source=='link':
            other=topic(c,dst)
            common=set(r['tags'].lower().split()) & set(other['tags'].lower().split())
            if common:why='共同检索词为 '+'、'.join(sorted(common)[:3])+'。'
    return dict(src=k,dst=dst,type=kind,reason=why,origin=source)
def decisions(c,p,owners):
    for r in c.execute("select * from cards where project=? and type='decision' and state!='deleted' order by stamp desc,id",(p,)):
        if not trusted(r['claim']+' '+r['scope']):continue
        src=one(c,"""select s.id,s.guid,s.book from evidence e join sources s on s.id=e.source and s.hash=e.hash
                  where e.id=? and s.project=? and s.guid!=? and e.role='user' and instr(s.user,e.quote)>0 order by s.id limit 1""",r['id'],p,DENY)
        state=r['state'] if src else 'stale'
        if one(c,"""select 1 from evidence e left join sources s on s.id=e.source and s.hash=e.hash and s.project=? and s.guid!=?
                  where e.id=? and e.role='proposal' and s.id is null""",p,DENY,r['id']):state='stale'
        key=owners.get(r['id'],'')
        yield dict(id=r['id'],topic=key,state=state,claim=r['claim'] if src else '',scope=r['scope'] or '仅原任务',
                   source=src['id'] if src else '',guid=src['guid'] if src and src['book'] else '')
def build(c,p,section=''):
    rows={r['id']:r for r in c.execute('select * from topics where project=? order by title,id',(p,)) if trusted(r['title'])}
    owners={key:k for k,r in rows.items() for key in json.loads(r['members'])}
    modules={};nodes={};edges=[]
    for k,r in rows.items():
        m=module_for(p,r);title,desc,_=MODULES[m]
        state=health(c,r)
        n=dict(id=k,title=r['title'],module=m,label=r['label'],state=state,version=r['version'])
        nodes[k]=n
        modules.setdefault(m,dict(id=m,name=title,description=desc,topics=[]))['topics'].append(n)
    selected=[modules[m] for m in MODULES if m in modules and (not section or section in (m,MODULES[m][0]))]
    keys={n['id'] for b in selected for n in b['topics']}
    for k,r in rows.items():
        for dst in dict.fromkeys(json.loads(r['links'])):
            if k==dst or dst not in rows or not (k in keys or dst in keys):continue
            if any(nodes[x]['state'] not in ('active','candidate') for x in (k,dst)):continue
            e=edge(c,r,dst)
            e['state']='active' if e['origin']=='guide' and nodes[k]['state']==nodes[dst]['state']=='active' else 'candidate'
            edges.append(e)
    ds=[d for d in decisions(c,p,owners) if not section or d['topic'] in keys]
    return dict(project=p,modules=selected,edges=edges,decisions=ds)
def details(c,r):
    p=r['project'];k=r['id'];data=build(c,p,module_for(p,r))
    return dict(module=module_for(p,r),edges=[e for e in data['edges'] if k in (e['src'],e['dst'])],
                decisions=[d for d in data['decisions'] if d['topic']==k])
def route(c,p,q):
    """Return a compact route and at most two full summaries. Local only."""
    matched=[m for m,(_,_,words) in MODULES.items() if any(w.casefold() in q.casefold() for w in words.split())]
    overview=re.search(r'项目知识地图|项目地图|全局架构|整体架构|项目概览|项目全貌|项目结构|项目知识概览|(?:熟悉|介绍|了解|入门|接手|梳理|概览).{0,12}(?:项目|ProjectW)|项目.{0,6}(?:哪些模块|入门|全貌|架构概览)',q,re.I)
    decision=re.search('决策|为什么采用|为何选择|当初|否决|做过哪些选择|历史取舍',q)
    broad=re.search('重构|改造|跨模块|设计约束|历史问题|有哪些坑|整体设计|技术方案|模块概览|整体流程|系统架构|知识地图|梳理|有哪些风险',q)
    trouble=re.search('排查|定位问题|异常|不正确|不对|不准|错位|偏移|打断|出错|卡住|根因|失效|无响应|不起作用|有问题|回不去|有偏差',q)
    if not any((overview,decision,broad,trouble)):return None
    data=build(c,p)
    blocks=data['modules']
    from validation import project_now
    nodes={n['id']:n for b in blocks for n in b['topics'] if n['state']=='active' and project_now(c,topic(c,n['id']),q)}
    if not nodes:return []
    hits=[r['id'] for r in find(c,p,q,4,True) if r['id'] in nodes]
    mids=[b['id'] for b in blocks if b['id'] in matched]
    if not mids and hits:mids=[nodes[hits[0]]['module']]
    if not mids and not overview and not decision:return None
    if decision and not mids and not overview and not re.search('项目决策|历史决策|决策索引|所有决策|做过哪些选择',q):return None
    if trouble and not (broad or decision or overview) and not hits:
        if not re.search('坐椅|坐下|座椅|交互|起身|离开椅子',q) or 'interaction' not in mids:return None
        hits=[k for k in ('leave','navigation') if k in nodes]
    focus=bool(mids) and (not overview or bool(broad and not re.search('项目知识地图|项目地图',q)))
    modules=[b for b in blocks if not focus or b['id'] in mids]
    result=[]
    def add(k,line,v=None):
        if not trusted(line):return
        result.append((k,v or int(digest(line)[:12],16),line))
    if overview or broad:
        lines=[]
        for b in modules:
            active=[n for n in b['topics'] if n['id'] in nodes]
            if not active:
                if overview:lines.append(f"{b['name']} (map {b['id']}) 暂无可自动引用的主题。")
                continue
            entries='、'.join(n['id'] for n in active[:5])
            lines.append(f"{b['name']} (map {b['id']}) {b['description']} [{entries}]")
        if lines:add('map.'+p+'.'+','.join(b['id'] for b in modules),'[知识地图 · 按模块查阅，历史记录需核对版本]\n'+'\n'.join(lines[:7]))
    chosen=hits[:1]
    if broad and mids and not overview:
        pool=[n['id'] for b in modules for n in b['topics'] if n['id'] in nodes]
        chosen=[k for k in hits if k in pool]+[k for k in pool if k not in hits]
    if overview and not focus:chosen=[]
    if (trouble or broad) and chosen:
        for e in data['edges']:
            if e['state']!='active' or chosen[0] not in (e['src'],e['dst']):continue
            other=e['src'] if e['dst']==chosen[0] else e['dst']
            if other not in nodes:continue
            if other not in chosen:chosen.append(other)
            if other in chosen[:2]:
                add('edge.'+p+'.'+e['src']+'.'+e['dst'],f"[{e['type']} · {e['src']} → {e['dst']}] {e['reason']}")
                break
    if decision or broad:
        entries=[]
        for d in data['decisions']:
            k=d['topic']
            if k not in nodes or d['state'] not in ('accepted','verified'):continue
            if mids and nodes[k]['module'] not in mids:continue
            if not mids and not decision:continue
            entries.append(f"{k} · card {d['id']}（{d['scope']}）")
        if entries:
            add('decisions.'+p+'.'+','.join(mids),'[历史决策索引 · 不代表当前授权] '+'，'.join(entries[:4])+'。可用 decisions 查原文依据。')
    for k in chosen[:2]:
        r=topic(c,k)
        add('topic.'+k,present(c,r,q),r['version'])
    return result or None
def inject_map(c,p,q,sid,shadow):
    plan=route(c,p,q)
    if plan is None:return None
    result=[]
    import diagnostics as dg
    dg.skip('')
    for k,v,line in plan:
        i=k.removeprefix('topic.') if k.startswith('topic.') else k.split('.')[0]+'.'+digest(k)[:6]
        reason='同版去重' if one(c,'select 1 from seen where sid=? and id=? and version=?',sid,k,v) else '长度限制' if sum(map(len,result))+len(line)>1360 else ''
        dg.candidate(i,v,reason or ('影子模式' if shadow else '返回'))
        if reason:continue
        result.append(line)
        if not shadow:c.execute('replace into seen values(?,?,?)',(sid,k,v))
        log(c,'shadow' if shadow else 'map-hit',k)
    c.commit()
    return [] if shadow else result
def cloud_rows(c,p,b,data):
    from validation import may_send
    data=dict(data)
    data['modules']=[dict(m,topics=[n for n in m['topics'] if n['state']=='active' and may_send(c,topic(c,n['id']))]) for m in data['modules']]
    data['modules']=[m for m in data['modules'] if m['topics']]
    data['edges']=[e for e in data['edges'] if e['state']=='active']
    links={};names={}
    for group in data['modules']:
        for n in group['topics']:
            k=n['id'];cl=cloud(c,k)
            names[k]=n['title']
            if n['state']=='active':
                if not cl or cl['flag'] or cl['book']!=b or cl['version']!=n['version']:return []
                links[k]=cl['guid']
    if not names:return []
    active=sum(n['state']=='active' for m in data['modules'] for n in m['topics'])
    hist=sum(history(n) for m in data['modules'] for n in m['topics'])
    heading=f"{len(data['modules'])} 个模块   ·   {active-hist} 篇可参考   ·   {hist} 篇历史经验"
    if len(names)>len(links):heading+=f"   ·   {len(names)-len(links)} 篇暂停引用"
    rows=[['h',GROUPS[p]+' · 项目知识地图'],
          ['k',heading],
          ['p','按任务选择模块，点标题看分析、验证方法和原始资料。历史经验仅说明当时情况，当前版本须另行核查。查历史取舍请看末尾的决策索引。'],
          ['k','  /  '.join(m['name'] for m in data['modules'])]]
    for i,group in enumerate(data['modules'],1):
        rows.extend([['h',f"{i:02d}   {group['name']}"],['p',group['description']]])
        for n in group['topics']:
            k=n['id'];state=n['state']
            label=n['label'] if state=='active' else STATES.get(state,'待复核')
            prefix='【含历史经验】' if mixed(n) else '【历史经验】' if history(n) and not n['title'].startswith('【历史经验】') else ''
            text=f"{prefix}{n['title']}  ·  {label}" 
            if k not in links:
                rows.append(['p',text]);continue
            rows.append(['a',text,links[k]])
            if state=='active':
                first=topic(c,k)['summary'].partition('。')[0]
                if mixed(n):first='已核对源码位置，旧行为仅作历史参考'
                if history(n) and n['label']!='历史经验':first='仅限旧资料所述场景，当前版本须复查'
                if first and len(first)<=108:rows.append(['p',first+'。'])
            for e in data['edges']:
                if e['src']!=k or e['dst'] not in links:continue
                mark='待核实 · ' if e['state']!='active' else ''
                reason=e['reason'] if e['origin']!='suggestion' else '原文摘录「'+e['reason']+'」'
                rows.append(['p',mark+e['type']+' · '+reason])
                rows.append(['a','↳ '+names[e['dst']],links[e['dst']]])
    rows.extend([['h','决策索引'],['p','按原任务回查当时的授权和取舍。历史选择不代表当前实施状态，也不授予新任务权限。']])
    visible=[d for d in data['decisions'] if d['topic'] in links and not history(topic(c,d['topic'])) and d['state'] in ('accepted','verified','rejected','superseded') and d['source']]
    if not visible:rows.append(['p','当前没有关联到可查主题的已确认决策。'])
    previous=None
    for d in sorted(visible,key=lambda x:(x['topic'],x['state'],x['scope'])):
        k=d['topic']
        heading=DS[d['state']]+' · '+names[k]+' · '+d['scope']
        if previous!=heading:rows.append(['k',heading])
        previous=heading
        gloss={'8ebc5b6e649c64a9':'当次 ECPate 优化获准修改 C++，具体技术方案仍待验证。',
               'b150fcc417188bce':'当次分析决定撤回 TraceServices 修改，由用户提供采样时间点。'}
        text=gloss.get(d['id'],d['claim']) if p=='ProjectW' and d['state']=='accepted' else d['claim']
        rows.append(['p',text])
        rows.append(['a','查阅原始记录' if d['guid'] else '查阅主题',d['guid'] or links[k]])
    return rows
def confirm_map(c,w,b,key,guid):
    """Recover a lost write response only when the intended map can be read back."""
    from topic_sync import track
    pending=json.loads(get(c,key+':pending','null') or 'null')
    if not pending or pending['book']!=b or pending['id'] not in (None,guid):return False
    x=w.call('get',b,id=guid)
    if (x['id']!=guid or x['book']!=b or not x.get('active') or x.get('resources')
        or x['title']!=pending['title'] or x['rev']<=pending['rev']):return False
    text=plain(x['body'])
    if digest(text,x.get('links'))!=pending['content']:return False
    with c:
        put(c,key+':signature',pending['signature'])
        put(c,key+':published',now())
        c.execute('delete from meta where k=?',(key+':pending',))
        # track also preserves the previous local snapshot in topic_log.
        track(c,key,x,text,pending['version'],b)
    dg.publications[key]='写入并回读'
    return True

def sync_map(c,w,b,notes,p):
    g=GROUPS[p];key='map-'+g;cl=cloud(c,key)
    title='00 项目知识地图 · '+g
    fixed=[n for n in notes.values() if n['title']==title]
    if cl:
        n=notes.get(cl['guid'])
        if cl['book']!=b or cl['flag'] or not n:return 'protected'
        if n['rev']!=cl['rev']:
            return 'recovered' if confirm_map(c,w,b,key,n['id']) else 'protected'
        legacy=title+f" · v{cl['version']:04d} 〔主题 {key} · {cl['version']}〕"
        if n['title'] not in (title,legacy) or any(x['id']!=n['id'] for x in fixed):return 'protected'
    elif fixed:
        return 'recovered' if len(fixed)==1 and confirm_map(c,w,b,key,fixed[0]['id']) else 'protected'
    elif any(n['title'].startswith(title+' · v') for n in notes.values()):
        return 'protected'
    rows=cloud_rows(c,p,b,build(c,p))
    if not rows:
        from validation import may_send
        if not cl or any(health(c,r)=='active' and may_send(c,r) for r in c.execute('select * from topics where project=?',(p,))):return 'waiting'
        rows=[['h',g+' · 项目知识地图'],['p','暂无可引用主题。原始笔记保留，使用前请核对来源。']]
    signature=digest(rows)
    changed=get(c,key+':signature')!=signature
    if cl and n['title']==title:
        if not changed:return 'current'
        if len(rows)>2 and now()-int(get(c,key+':published',0))<1800:return 'queued'
    text='\n'.join(r[1] for r in rows)
    links=[r[2] for r in rows if r[0]=='a']
    if not trusted(title+'\n'+text):return 'blocked'
    # One stable GUID per project. The first migration retires the previous-map
    # link, which would otherwise eventually point to the map itself.
    target=dict(id=cl['guid'],rev=cl['rev'],version=cl['version']) if cl else dict(create=True)
    pending=dict(book=b,id=target.get('id'),rev=target.get('rev',0),title=title,
                 version=cl['version']+int(changed) if cl else 1,
                 signature=signature,content=digest(text,links))
    with c:put(c,key+':pending',pack(pending))
    saved=w.call('writeMap',b,rows=rows,**target)
    if not confirm_map(c,w,b,key,saved['id']):raise ValueError('map readback')
    return 'updated' if cl else 'created'

