"""Read-only paged projections for the local dashboard. Never authorizes a review."""
import contextlib, datetime, json, sqlite3, threading, time, secrets
from collections import Counter, OrderedDict, defaultdict
from pathlib import Path
import dashboard as ui
import validation as val
import batches, verify_ai
from base import DATA, DENY, cfg, day, now, get, one, load, brief, clean
from topics import health, GROUPS

SIZE=30
D=ui.D
lock=threading.Lock()
cache=OrderedDict()
watchers={}
epoch=None
generation=''
proofs=()
def stamp(path):
    try:
        st=path.stat()
        return st.st_mtime_ns,st.st_size,st.st_ino
    except OSError:return None

def version():
    # data_version only compares values read by the same connection.
    global proofs
    db=[]
    for path in (DATA/'knowledge.sqlite',ui.DB):
        ident=path.stat().st_ino
        if path not in watchers or watchers[path][0]!=ident:
            if path in watchers:watchers[path][1].close()
            conn=sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,check_same_thread=False,timeout=.4)
            watchers[path]=(ident,conn)
        db.append((ident,watchers[path][1].execute('pragma data_version').fetchone()[0]))
    if not epoch or db[0]!=epoch[0]:
        proofs=tuple(Path(x[0]) for x in watchers[DATA/'knowledge.sqlite'][1].execute("select distinct path from proof where path!=''"))
    files=(DATA/'heartbeat.json',DATA/'settings.json',D/'options.json',D/'last-fault.json',D/'spool',*proofs)
    # The clock only matters when a scheduled boundary is crossed.
    beat=load(DATA/'heartbeat.json',{})
    pause=int(get(watchers[DATA/'knowledge.sqlite'][1],'pause',0))
    diag=watchers[ui.DB][1]
    pending=diag.execute('select count(*) from question_previews where expires>?',(now(),)).fetchone()[0] if ui.previews_ready(diag) else 0
    return (*db,day(),tuple(map(stamp,files[:5])),tuple(map(stamp,proofs)),
            bool(beat.get('next') and now()>beat['next']+600),pause>now(),pending)

def cached(key,build):
    if key not in cache:
        result=build()
        if len(cache)>=12:cache.popitem(last=False)
        cache[key]=result
    cache.move_to_end(key)
    return cache[key]

def snapshot(c,p):
    """One pass over narrow metadata. Exceptional health checks stay with topics.health."""
    clouds={r['id']:r for r in c.execute('select id,version,flag from topic_cloud')}
    pages={r['k']:r for r in c.execute('select * from v_pages')}
    versions={(v['id'],v['version']):v for v in pages.values()}
    refs={r['id']:r for r in c.execute('select id,project,kind,hash from sources where guid!=? and (?="" or project=?)',(DENY,p,p))}
    cards={r['id']:r for r in c.execute('select a.id,a.project,a.version,a.state,a.title,b.path from cards a left join proof b on a.id=b.id where (?="" or a.project=?)',(p,p))}
    special={x[0] for x in c.execute("select k from v_items where mode='paused' and why like '新摘录%' and kind='主题'")}
    stopped={x[0] for x in c.execute("select k from meta where k like 'stop:%' and v!=''")}
    topics={}; latest=[]; progress={}
    for t in c.execute("select id,title,label,project,state,version,refs,members from topics where (?='' or project=?) order by stamp desc,id",(p,p)):
        k=t['id'];cl=clouds.get(k); keys=json.loads(t['refs']);members=json.loads(t['members'])
        state=t['state']
        if cl and cl['flag']:state=cl['flag']
        elif any(r not in refs or refs[r]['project']!=t['project'] or refs[r]['hash']!=h for r,h in keys.items()):state='stale'
        elif any(r not in cards or cards[r]['project']!=t['project'] or cards[r]['version']!=v or cards[r]['state'] not in ('verified','accepted','candidate') for r,v in members.items()):state='stale'
        elif (k in pages or k in special or 'stop:'+k+':'+str(t['version']) in stopped or
              any(refs[r]['kind']=='fragment' for r in keys) or any(cards[r]['path'] for r in members)):
            state=health(c,t)
        topics[k]=state
        active=state=='active'
        cloud='同步冲突，请核对云端' if cl and cl['flag'] else '已同步' if cl and cl['version']==t['version'] else '等待同步' if active else '仅本地'
        label='已生成正式主题，可自动引用' if active else '已拒绝收录' if t['state']=='rejected' else '待复核，暂停自动引用'
        detail=label;sync=cloud
        if t['label'].startswith('历史经验'):
            detail='历史经验，当前版本尚需核对'
            if not val.may_send(c,t):sync='试跑结果仅本地'
        for r in keys:progress.setdefault(r,detail+' · '+sync)
        if k in pages:
            label='历史经验 · 仅供回顾' if active else '暂停引用'
            if not pages[k]['export']:cloud='试跑结果仅本地'
        elif active:label='历史经验 · 限旧资料场景' if val.history(t) else '源码定位 · 含历史经验' if val.mixed(t) else '已核对 · 限原适用范围'
        elif t['state']=='candidate':label='待验证线索 · 不作事实引用'
        elif state=='stale':label='依据变化 · 暂停引用'
        latest.append(dict(title=t['title'],state=label,cloud=cloud,p=t['project'],id=k,version=t['version']))
    pending=set()
    for k,card,src in c.execute("select id,card,source from supplements where state='pending'"):
        if k in topics:pending.add(k+':'+card+':'+src)
        progress[src]='补充内容待复核，暂未合入正式主题。'
    reserved=[r[0] for r in c.execute("select keys from v_runs where state='reserved'")]
    leads={(r[0],r[1]) for r in c.execute("select id,version from v_claims where grade='lead'")}
    items=[];counts=Counter()
    for z in c.execute("select * from v_items where (?='' or p=?) and mode!='closed' order by stamp desc,title,id",(p,p)):
        k=z['k'];i=z['id'];v=z['version'];status=topics.get(k)
        if not status or status=='rejected' or (i not in pending and (i!=k+'::' or status=='active')):continue
        mode=z['mode'];grade=z['grade'];why=z['why']
        if any('"'+i+'"' in s for s in reserved):mode='queued'
        if status in ('stale','unavailable','review','conflict') and mode not in ('paused','reject','hold','unknown'):
            mode='paused';grade='lead';why='来源或版本变化，等待重新校验。'
        page=versions.get((i,v))
        title=z['title']
        if z['kind']=='补充':
            card=cards.get(i.split(':')[1])
            if card and card['project']==z['p'] and card['title'] and card['title']!=title:title+=' · '+brief(card['title'],46)
        if page and mode=='done' and topics.get(page['k'])!='active':
            mode='paused';grade='lead';why='历史部分有新反例或依赖变化，暂停引用。'
        groups={val.MODE.get(mode,mode),val.LABEL[grade],'全部'}
        if mode=='paused':groups.add('待自动验证')
        if mode=='done' and (i,v) in leads:groups.add('待验证线索')
        counts.update(groups);counts[mode]+=1
        items.append(dict(p=z['p'],title=title,id=i,v=v,kind=z['kind'],status=mode,mode=val.MODE.get(mode,mode),grade=val.LABEL[grade],why=why,groups=sorted(groups),cloud='试跑结果仅本地' if page and not page['export'] else '已有云端版本' if k in clouds else '仅本地',stamp=z['stamp']))
    return dict(latest=latest,items=items,counts=counts,progress=progress)

def evidence(c,entry):
    k,card,src=entry['id'].split(':')
    t=one(c,"select refs,members from topics where id=? and project=?",k,entry['p'])
    refs=json.loads(t['refs'])
    if card:refs[src]=True
    quotes=[]
    for key in ([card] if card else json.loads(t['members'])):
        for r in c.execute("""select s.title,e.role,e.quote,s.user,s.answer,e.source from evidence e
          join cards a on a.id=e.id join sources s on s.id=e.source and s.hash=e.hash
          where e.id=? and e.role in ('user','answer') and a.state in ('candidate','verified','accepted')
          and a.project=? and s.project=?""",(key,entry['p'],entry['p'])):
            if r['source'] in refs and r['quote'] in r[r['role']]:
                quotes.append(dict(title=brief(r['title'],80),quote=clean(r['quote']),role='用户' if r['role']=='user' else '回答'))
    return quotes

def review_detail(c,x):
    z=dict(id=x['id'],version=x['v'])
    a=one(c,"select result from v_ai where id=? and version=? order by stamp desc limit 1",x['id'],x['v'])
    return dict(**x,proof=evidence(c,x),claims=val.compact(c,z),finding=json.loads(a[0])['finding'] if a else '')

def search_text(c,items,names):
    # Only built on a search, never on overview refresh or page navigation.
    claims=defaultdict(list)
    for i,v,s in c.execute("select id,version,claim from v_claims order by card"):claims[i,v].append(s)
    # Apply the same project, source version and exact quote restrictions as evidence().
    entries={x['id']:x for x in items}
    selected=defaultdict(list)
    topics={r[0]:(json.loads(r[1]),json.loads(r[2])) for r in c.execute('select id,refs,members from topics')}
    for i in entries:
        k,card,src=i.split(':')
        refs,members=topics[k]
        for key in [card] if card else members:
            selected[key].append((i,refs,src))
    quotes=defaultdict(list)
    for e in ui.batches(c,"""select e.id,e.source,s.project,s.title,e.quote from evidence e
          join cards a on a.id=e.id join sources s on s.id=e.source and s.hash=e.hash
          where e.id in (@ids) and e.role in ('user','answer') and a.project=s.project
          and a.state in ('candidate','verified','accepted')
          and instr(case e.role when 'user' then s.user else s.answer end,e.quote)>0""",list(selected)):
        text=[brief(e['title'],80),clean(e['quote'])]
        for i,refs,src in selected[e['id']]:
            if entries[i]['p']==e['project'] and (e['source'] in refs or e['source']==src):
                quotes[i].extend(text)
    return {i:' '.join([x['title'],x['why'],names.get(x['p'],x['p']),*quotes[i],*claims[i,x['v']]]).lower()
            for i,x in entries.items()}

def paginate(result,key,rows,pages):
    index=max(0,min(int(pages.get(key,0)),max(0,(len(rows)-1)//SIZE)))
    result['pages'][key]=dict(index=index,total=len(rows),size=SIZE)
    return rows[index*SIZE:(index+1)*SIZE]

def aggregates(d,p,since):
    args=(since,p,p)
    counts=Counter()
    daily=defaultdict(lambda:[0,0])
    for at,status in d.execute("select at,status from turns where at>=? and (?='' or p=?)",args):
        if status in ('已返回','无匹配','命中未加载','同会话已返回','章节暂停或待核实'):
            daykey=str(datetime.date.fromtimestamp(at))
            daily[daykey][0]+=1; counts['rounds']+=1
            if status!='无匹配':daily[daykey][1]+=1;counts['hits']+=1
    usage=d.execute("select u.level,u.rating from usage_reviews u join turns r using(s,t,p) where r.at>=? and (?='' or r.p=?)",args)
    counts.update(ui.usage.counts(usage))
    for k,n in d.execute("select kind,count(*) from changes where at>=? and (?='' or p=?) group by kind",args):
        if '新增主题' in k or '修订主题' in k:counts['changes']+=n
        if k=='待审补充':counts['pending']+=n

    return dict(counts,daily=daily)

def navigation(d,c):
    projects=sorted({x[0] for x in c.execute('select distinct project from sources union select distinct project from topics union select distinct project from guide_modules')}|{x[0] for x in d.execute('select distinct p from turns union select distinct p from daily_stats where p!="全局"')})
    return {k:GROUPS.get(k,'未识别项目' if k=='Unknown' else '其他项目 '+str(i+1) if k.startswith('Other/') else ui.display(k) or '未识别项目') for i,k in enumerate(projects)}

def timeline(d,c,p,since):
    turns=ui.rows(d,"select * from turns where at>=? and (?='' or p=?) order by at desc,p,s,t",since,p,p)
    ui.names_for_turns(d,c,turns)
    titles={}
    for x in turns:
        if x.get('title'):titles.setdefault((x['p'],x['s']),x['title'])
    for x in turns:x['session']=titles.get((x['p'],x['s']),'未命名会话')
    return turns

def turnmatch(x,q,names):
    status=x['status'];n=x.get('matched') or 0
    label={'已返回':f"找到 {n} 条，返回 {x.get('loaded') or 0} 条",'无匹配':'未找到相关知识 muted','命中未加载':f"未返回 找到 {n} 条，本轮未加载。 muted",'超时':'检索超时 无法确认是否有相关知识。请查看本轮事件记录。 amber','检索异常':'检索异常 无法确认是否有相关知识。请查看本轮事件记录。 amber'}.get(status,'未检索 muted' if status.startswith('未检索') else '结果待确认 暂时无法确认检索结果，请查看本轮事件记录。 muted')
    return q in ' '.join([x['s'],x['t'],x['p'],names.get(x['p'],''),status,x.get('question') or '提问待索引',x['session'],x.get('words') or '',label]).lower()

def view(d,c,p,req):
    tab=req['tab'];days=req['days'];pages=req['pages'];q=req['q'].strip().lower()
    since=int(datetime.datetime.combine(datetime.date.today()-datetime.timedelta(days=days-1),datetime.time.min).timestamp())
    if tab not in (0,1) or req.get('id'):raise ValueError('L3 paused')
    data={'counts':{}}
    names=cached('names',lambda:navigation(d,c))
    opts=ui.options_diag()
    cap=dict(counts=data['counts'],items=[],latest=[])
    result=dict(pages={},projects=list(names),projectNames=names,now=now(),capture=cap,turns=[],jobs=[],changes=[],reviews=[],events=[],
        collect=opts['enabled'] and opts['collect'],analysis=opts['enabled'] and opts['analysis'],
        heartbeat=load(DATA/'heartbeat.json',{}),fault=load(D/'last-fault.json',{}),
        phases=ui.rows(d,"select at,stage,result,detail,ms,batch from events where p='全局' order by seq desc limit 15"))
    def page(key,rows):return paginate(result,key,rows,pages)
    if tab==0:
        result['stats']=cached(('stats',p,days),lambda:aggregates(d,p,since))
        result['knowledge']={'docs':dict(c.execute("select level,count(*) from guides where state='published' and (?='' or project=?) group by level",(p,p))),'due':int(get(c,'guide.next',0)) if json.loads(get(c,'guide.schedule','{}')).get('enabled',1) else 0}
    if tab==0:
        result.update(budget=one(c,'select count(*) from usage where day=?',day())[0],daily=cfg()['daily'],backlog=len(list((D/'spool').glob('*.json'))))
        turns=ui.rows(d,"select * from turns where at>=? and (?='' or p=?) order by at desc,p,s,t limit 8",since,p,p)
        ui.names_for_turns(d,c,turns)
    else:
        turns=cached(('turns',p,days),lambda:timeline(d,c,p,since))
        wanted=set()
    if tab==1:
        turns=page('turns',[x for x in turns if not q or turnmatch(x,q,names)])
    result['turns']=[dict(x) for x in turns]
    ui.add_traces(d,c,result['turns'])
    for r in result['turns']:
        records=ui.usage.items(d,ui.key_of(r))
        if records:r['usageText']=ui.usage.totals(records)

    return result

def job_rows(c,p):
    return ui.rows(c,"""select j.state,j.tries,j.reason,j.due,s.id,s.project p,s.sid s,s.tid t,case when j.hash=s.hash then s.title end sourceTitle,
        coalesce(l.lane,'history') lane from jobs j join sources s on s.id=j.id left join capture_class l on l.id=j.id
        where (?='' or s.project=?) and j.state in ('ready','running','retry','failed') and s.guid!=?
        order by j.tries desc,s.rank desc,s.id""",p,p,DENY)

def queue_stats(c,p,cap):
    counts=Counter()
    for lane,state,n in c.execute("""select coalesce(l.lane,'history'),j.state,count(*) from jobs j join sources s on s.id=j.id left join capture_class l on l.id=j.id
        where (?='' or s.project=?) and j.state in ('ready','running','retry','failed') and s.guid!=?
        group by coalesce(l.lane,'history'),j.state""",(p,p,DENY)):
        counts['total']+=n;counts[lane]+=n;counts[state]+=n
        if state!='failed':counts[lane+'Open']+=n
    daily,tokens=batches.spent(c,'daily')
    o=cfg()
    blocked=one(c,"select status from capture_batches where status in ('reserved','unknown','hold')")
    why='等待核对未结算的用量或异常批次。' if blocked else '今日次数已用完，额度恢复后继续。' if daily>=o['daily'] else '今日 Token 余额不足以开始下一批。' if o['tokens']-tokens<30000 else '提炼已暂停，请检查服务状态。' if int(get(c,'pause',0))>now() or not o['extract'] else ''
    history=get(c,'historyEnabled')=='1'
    pilot,pt=batches.spent(c,'pilot')
    cap.update(jobCounts=counts,why=why,history=history,pilot=pilot,pt=pt,remaining=max(0,o['daily']-daily),tokens=max(0,o['tokens']-tokens))

def response(q):
    global generation,epoch
    p=q.get('p','')
    req=json.loads(q['request'])
    if req['tab'] not in range(5) or not 1<=req['days']<=90 or not isinstance(req['pages'],dict):raise ValueError()
    with lock:
        current=version()
        if current!=epoch:
            if not epoch or current[0]!=epoch[0] or current[4]!=epoch[4]:
                cache.clear()
            elif current[1:3]!=epoch[1:3] or current[-1]!=epoch[-1]:
                for key in list(cache):
                    if key=='names' or key[0] not in ('kb','jobs'):del cache[key]
            epoch=current
            generation=secrets.token_hex(12)
        if q.get('since')==generation and not req.get('id'):return dict(unchanged=True,now=now())
        with contextlib.closing(ui.open_db(True)) as d,contextlib.closing(ui.readkb()) as c:
            d.execute('begin');c.execute('begin')
            if not val.enabled(c):return dict(legacy=True)
            result=view(d,c,p,req)
        result['revision']=generation
        return result
# End of main module
from validation import LABEL
def audit(c,p):
    return [dict(title=r['title'],p=r['p'],stamp=r['stamp'],actor=r['actor'],scope='、'.join(dict.fromkeys(v[0] for v in c.execute("select scope from v_claims where id=? and version=? and grade=?",(r['id'],r['version'],r['grade'])))) or '限原始证据版本',prev=LABEL.get(r['prev'],'首次检查'),grade=LABEL[r['grade']],why=r['reason']) for r in c.execute("select v.*,i.p,i.title from v_changes v join v_items i using(id) where (?='' or i.p=?) order by v.seq desc limit 50",(p,p))]

def turn_progress(c,p,turns,progress):
    lanes=dict(c.execute("select id,lane from capture_class"))
    daily,tokens=batches.spent(c,'daily')
    o=cfg()
    blocked=one(c,"select status from capture_batches where status in ('reserved','unknown','hold')")
    why='等待核对未结算的用量或异常批次。' if blocked else '今日次数已用完，额度恢复后继续。' if daily>=o['daily'] else '今日 Token 余额不足以开始下一批。' if o['tokens']-tokens<30000 else '提炼已暂停，请检查服务状态。' if int(get(c,'pause',0))>now() or not o['extract'] else ''
    history=get(c,'historyEnabled')=='1'
    grouped=defaultdict(list)
    for r in ui.batches(c,"select s.id,s.sid,s.tid,s.kind,s.project,j.state from sources s left join jobs j on j.id=s.id where s.sid in (@ids) order by s.kind='fragment' desc",list({x['s'] for x in turns})):
        grouped[r['sid'],r['tid']].append(r)
    for x in turns:
        for r in grouped[x['s'],x['t']]:
            if r['project']!=x['p'] and r['kind']!='fragment':continue
            k=r['id'];state=r['state']
            if k in progress:x['capture']=progress[k];break
            if state in ('ready','retry'):
                x['capture']='历史任务已登记，等待安排试跑或集中处理。' if lanes.get(k)=='history' and not history else why or '已排队，等待提炼。'
            elif state:x['capture']={'failed':'提炼失败，请查看队列原因。','running':'正在提炼。','done':'已处理，尚未生成独立主题。','skipped':'处理后未发现可复用结论。','filtered':'材料未通过安全检查。'}.get(state,'请核对处理状态。')
            else:x['capture']='未入队，尚未识别出可独立提炼的内容。'
            if state:break
