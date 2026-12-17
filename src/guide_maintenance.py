"""Persistent article retries, version-specific holds and batch accounting."""
from guide_store import *
from guide_updates import location

QUEUE='guide.recheck.'
PREFIX='guide.issue.'
GOOD={'created','updated','unchanged','recovered'}

def records(c,prefix):
    return [json.loads(r[0]) for r in c.execute('select v from meta where k glob ? order by k',(prefix+'*',))]

def pending(c,mid=None):
    return {x['doc']:x for x in records(c,PREFIX) if not mid or x['m']==mid}

def safe_reason(value):
    t=brief(str(value),260)
    return t if t and safe(t) and not re.search(r'(?i)(?:[a-z]:[\\/]|https?://|[\w-]{48,})',t) else '需核对依据，详情已隐藏'

def track(c,mid,doc,run,reason,kind='自动重试',*,task=None,sections=(),first=None,slot=None):
    old=json.loads(get(c,PREFIX+doc,'{}'))
    newrun=run!=old.get('run')
    item=dict(m=mid,doc=doc,run=run,first=old.get('first',first or run),kind=kind,
              reason=safe_reason(reason),count=old.get('count',0)+int(newrun and run>0 and kind!='等待执行'),
              sections=sorted(set(sections)|set(old.get('sections',[]))),stamp=now(),
              ignored=old.get('ignored',False) and not newrun,
              task=task or old.get('task'),slot=slot or old.get('slot',''))
    put(c,PREFIX+doc,pack(item))
    return item

def resolve(c,doc,run):
    old=json.loads(get(c,PREFIX+doc,'{}'))
    if old:
        put(c,'guide.resolved.'+str(old['first'])+'.'+doc,pack(dict(doc=doc,first=old['first'],last=old['run'],run=run)))
        c.execute('delete from meta where k=?',(PREFIX+doc,))
    return old

def mark(c,g,sec,why):
    """Record confirmed source changes only. Do not turn a slow read into invalidation."""
    name=g['id']+'/'+sec['key']
    tag=QUEUE+name
    if why in ('关联片段变化','依据缺失或索引已变','引用不完整') and not get(c,tag):
        own=not c.in_transaction
        try:
            if own:c.execute('begin immediate')
            row=one(c,'select version from guides where id=?',g['id'])
            if row and row[0]==g['version'] and not get(c,tag):
                put(c,tag,pack(dict(doc=g['id'],key=sec['key'],m=g['m'],since=now(),state='待核实',reason=why)))
                c.execute('delete from meta where k=?',('guide.audited.'+name,))
            if own:c.commit()
        except sqlite3.OperationalError:
            if own:c.rollback()
            # Read-only clients still withhold the result.
    return why or ('等待复核' if get(c,tag) else '')

def check(c,g,s,cache):
    from dialog import verify_refs
    return mark(c,g,s,verify_refs(c,g,s,cache)[2])

def migrate(c):
    if get(c,'guide.maintenance.v1'):return
    with c:
        for x in records(c,QUEUE):
            if x['state']!='需处理':continue
            doc=x['doc']
            row=one(c,"select id from guide_runs where reason like ? order by id desc limit 1",'章节复核 '+doc+' %')
            run=row[0] if row else 0
            reason=x['reason']
            finding=one(c,"select j.data from guide_jobs j join guide_usage u on j.k=u.stage and j.m=u.m where u.run=? and j.k like 'refresh-%' and j.phase='ok' and j.stamp<= (select end from guide_runs where id=?)",run,run)
            if finding:
                issues=json.loads(finding[0]).get('issues',[])
                if issues:reason='复核反馈 · '+safe_reason(issues[0])
            track(c,x['m'],doc,run,reason,sections=[x['key']])
        # Only import unresolved articles from the most recent build per module.
        for mid,run,raw in c.execute("""select m,run,data from guide_updates u where run=(
            select max(run) from guide_updates z join guide_runs r on z.run=r.id
            where z.m=u.m and r.end is not null and r.reason not like '章节复核 %'
            and r.reason not like '指定收录 %')""").fetchall():
            d=json.loads(raw)
            if d['phase']!='失败':continue
            plan=one(c,"select data from guide_jobs where m=? and k='plan' and phase='ok' and stamp<=(select end from guide_runs where id=?)",mid,run)
            tasks={t['key']:t for t in json.loads(plan[0])['topics']} if plan else {}
            for z in d['docs']:
                if z['result']!='未写入' or get(c,PREFIX+z['id']):continue
                g=one(c,'select version from guides where id=?',z['id'])
                if g and g[0]>z['before']:continue
                culprit=any(t.startswith(z['id']+' / ') for r in d.get('repairs',[]) for t in r['targets'])
                reason=d.get('error','复核中止') if culprit else '同批未写入，需单独复核'
                if culprit:
                    report=one(c,"select j.data from guide_jobs j join guide_usage u on j.k=u.stage and j.m=u.m where u.run=? and u.m=? and j.k like 'repair-%' and j.phase='ok' and j.stamp<=(select end from guide_runs where id=?) order by j.stamp desc limit 1",run,mid,run)
                    if report:
                        finding=next((i for i in json.loads(report[0]).get('issues',[]) if i.startswith(z['id'])),None)
                        if finding:reason='修正反馈 · '+safe_reason(finding)
                track(c,mid,z['id'],run,reason,
                      task=tasks.get(z['id'].split('.',1)[-1]))
        put(c,'guide.maintenance.v1',now())

def current(c):
    issues=pending(c)
    for x in records(c,QUEUE):
        if x['doc'] not in issues:
            issues[x['doc']]=dict(doc=x['doc'],m=x['m'],kind='待核实',reason=x['reason'],run=0,count=0,sections=[])
        if x['key'] not in issues[x['doc']]['sections']:issues[x['doc']]['sections'].append(x['key'])
    for x in records(c,'guide.publishcheck.'):
        issues.setdefault(x['doc'],dict(doc=x['doc'],m=x['m'],kind='待发布确认',reason=x.get('reason','发布待确认'),run=0,count=0,sections=[]))
    for x in issues.values():
        row=one(c,'select title from guides where id=?',x['doc'])
        x['title']=row[0] if row else (x.get('task') or {}).get('title',x['doc'])
        x.pop('task',None)
    return list(issues.values())

def outcome(d):
    if d.get('error'):return d.get('kind','自动重试')
    if d.get('cloud')=='protected' or d['result']=='人工保护':return '人工处理'
    if d['result']=='未写入' or d.get('review') in ('未通过','需处理'):return '失败'
    if d.get('cloud') not in GOOD and d.get('cloud')!='仅刷新本地依据':return '待发布确认'
    return '自动修复成功' if d.get('fixed') else '直接成功'

def finish_cloud(c,run,project,obj,per_doc):
    for d in obj['docs']:
        k=d['id']
        if d.get('error'):
            d['cloud']='未发布'
            continue
        d['cloud']=per_doc.get(k,'未确认')
        old=json.loads(get(c,PREFIX+k,'{}'))
        if d['cloud'] in GOOD:
            if old and (d['review']=='通过' or old['kind']=='待发布确认'):
                resolve(c,k,run)
                d.update(fixed=True,fromRun=old['first'],priorReason=old['reason'])
        else:
            kind='人工处理' if d['cloud']=='protected' else '待发布确认'
            row=one(c,'select flag from guide_cloud where id=?',k)
            issue=track(c,obj['mid'],k,run,(row and row[0]) or '云端写入或回读未确认',kind)
            d.update(kind=kind,error=issue['reason'],count=issue['count'])
        d['status']=outcome(d)


def supplement(a,packet,sections,hints,limit=82000):
    """Bounded, module-local additions. Never resolve paths supplied by a model."""
    direct=list(dict.fromkeys(k for s in sections for k in s['refs'] if k in a))
    text='\n'.join([*hints,*(s['body'] for s in sections),*(a[k]['text'][:900] for k in direct if a[k]['kind']=='code')])
    tokens=set(re.findall(r'[A-Za-z_][A-Za-z_0-9]{4,}',text))
    # Prioritise symbols named by the failed check, ahead of incidental calls.
    priority=set(re.findall(r'[A-Za-z_][A-Za-z_0-9]{3,}',' '.join(hints)))
    primary=set(priority)
    scope=' '.join(hints+[s['heading'] for s in sections])
    for words,anchors in [
        ('定时|调度|schedule|next_time','next_time planned_time schedule run launch_due'),
        ('复核|自动修正','review_batch verify repair'),
        ('发布|镜像|保护|adoption','adopt publish gload api collides'),
        ('附近交互|箭头|UpdatePerFrame|SetNearbyListSlot','UpdatePerFrame SetNearbyListSlot'),
        ('时效|章节自动|检索|引用','check mark verify_refs guard build'),
    ]:
        if re.search(words,scope):primary.update(anchors.split()[:2])
        if re.search(words,text):priority.update(anchors.split())
    nearby=[]
    for k,v in a.items():
        if v['kind']!='code' or k in direct:continue
        name=re.split(r'[.:#]',v['loc'].split('@')[0])[-1]
        if name in tokens or name in priority:
            nearby.append((0 if name in primary else 1 if name in priority else 2,k))
    used=len(pack(packet))
    for k in direct+[k for _,k in sorted(nearby)[:16]]:
        v=a[k]
        entry=[v['kind'],v['loc'],v['text']]
        extra=len(pack(entry))-len(pack(packet.get(k,[])))
        if used+extra>limit and k in direct and k not in packet:
            for victim in reversed(list(packet)):
                if victim in direct:continue
                used-=len(pack(packet.pop(victim)))
                if used+extra<=limit:break
        if used+extra>limit:continue
        used+=extra
        packet[k]=entry

def run_info(c,run):
    return json.loads(get(c,'guide.info.'+str(run),'{}'))

def classify(c,run,phase,records_):
    if phase in ('运行中','中断','待确认'):return phase
    docs=[d for r in records_ for d in r.get('docs',[])]
    done=sum(outcome(d) in ('直接成功','自动修复成功') for d in docs)
    if done and (done<len(docs) or phase!='完成'):return '部分成功'
    if docs and not done and phase=='完成':return '需处理'
    return phase

def run_rows(c):
    items=[dict(z) for z in c.execute('select r.*,count(u.id) calls,coalesce(sum(u.tokens),0) tokens from guide_runs r left join guide_usage u on u.run=r.id group by r.id order by r.id desc limit 20')]
    resolutions=records(c,'guide.resolved.')
    for r in items:
        rid=r['id'];info=run_info(c,rid)
        r['type']=info.get('type') or ('指定收录' if r['reason'].startswith('指定收录') else '旧章节复核' if r['reason'].startswith('章节复核') else '历史更新')
        modules=[json.loads(z[0]) for z in c.execute('select data from guide_updates where run=?',(rid,))]
        r['status']=classify(c,rid,r['phase'],modules)
        r['resolved']=[x for x in resolutions if x['first']<=rid<=x['last'] and any(x['doc']==d['id'] for m in modules for d in m.get('docs',[]) if d.get('error') or d['result']=='未写入')]
    return items

def verify_web(c,row,cache):
    sections=json.loads(row['body'])
    for s in sections:
        why=check(c,row,s,cache)
        if why:s.update(check=why,body='本节待核实 · '+why,heading='暂停引用')
    return sections


def reconcile_history(c):
    """Attach a later success only with a matching live chapter certification."""
    from dialog import verify_refs
    cache={}
    for rid,raw in c.execute("""select u.run,u.data from guide_updates u join guide_runs r on r.id=u.run
           where r.reason like '章节复核 %' and r.phase='需处理'""").fetchall():
        for d in json.loads(raw)['docs']:
            doc=d['id']
            if get(c,PREFIX+doc):continue
            g=one(c,"select * from guides where id=? and state='published'",doc)
            if not g:continue
            sections={s['key']:s for s in json.loads(g['body'])}
            keys=[s['key'] for s in d['changes']]
            def valid(key):
                if key not in sections or get(c,QUEUE+doc+'/'+key):return False
                fp,_,why=verify_refs(c,g,sections[key],cache)
                return not why and fp==get(c,'guide.audited.'+doc+'/'+key)
            if not keys or not all(valid(x) for x in keys):continue
            for run,data in c.execute("select run,data from guide_updates where run>? and m=? order by run",(rid,g['m'])):
                if any(z['id']==doc and z['review']=='通过' and z.get('cloud') in GOOD and z.get('after')==g['version'] for z in json.loads(data)['docs']):
                    put(c,'guide.resolved.'+str(rid)+'.'+doc,pack(dict(doc=doc,first=rid,last=rid,run=run)))
                    break

