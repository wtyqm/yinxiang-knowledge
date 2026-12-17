"""Reconcile committed knowledge with per-turn observations. No writes to knowledge."""
from diagnostics import *
from topics import GROUPS
from collections import defaultdict
batch=''
def new_batch():
    global batch
    publications.clear()
    batch=uuid.uuid4().hex[:12]
@quiet
def begin(c):
    if not enabled('background') or not c.execute('pragma database_list').fetchone()[2]:return
    new_batch()
    drain(1000)
    reconcile(c)
@quiet
def phase(c,name,result,start):
    if not batch or not enabled('background'):return
    ms=round((time.monotonic()-start)*1000)
    with contextlib.closing(open_db()) as d,d:
        if isinstance(result,dict) and 'topics' in result:result=result['topics']
        if result is None:result='完成'
        if isinstance(result,dict):
            status=result.get('status','完成')
            detail=' '.join(f'{k}={v}' for k,v in result.items() if isinstance(v,int) or k=='maps')
        else:status=str(result);detail=''
        evt(d,('全局','',''),name,status,detail,k=batch,ms=ms,batch=batch)
    reconcile(c)
def change_record(d,p,kind,i,old,new,links):
    key=digest(p,i,old,new,kind,batch)[:22]
    d.execute('insert or ignore into changes values(?,?,?,?,?,?,?,?,?)',(key,now(),p,kind,i,old,new,json.dumps(links),batch))
    for s,t in links:evt(d,(p,s,t),'地图' if i.startswith('map-') else '同步' if i.startswith('cloud/') else '知识',kind,i+' '+new,key,1,batch=batch)
def watch(d,p,item,v,kind,refs,initial):
    before=one(d,'select ver from snapshots where p=? and item=?',p,item)
    old=before[0] if before else ''
    if old==v:return
    d.execute('replace into snapshots values(?,?,?)',(p,item,v))
    if not initial:change_record(d,p,kind if not old or kind!='新增主题' else '修订主题',item,old,v,refs)
def reconcile(c):
    if not batch or not get(c,'topics'):return
    with contextlib.closing(open_db()) as d,d:
        purge_previews(d)
        have_previews=previews_ready(d)
        first=not one(d,"select 1 from snapshots where item='@init'")
        d.execute("insert or ignore into snapshots values('','@init','1')")
        pending=d.execute("select * from turns where closed=0 or closed>? ",(now()-86400,)).fetchall()
        sources={(x['sid'],x['tid'],x['project']):x for x in c.execute("select id,sid,tid,project,hash,rank from sources where kind!='manual' and guid!=?",(DENY,))}
        refs=defaultdict(list)
        for row in d.execute('select p,s,t from turns'):
            x=sources.get((row['s'],row['t'],row['p']))
            if x:refs[x['id'],x['hash']].append([row['s'],row['t']])
        waiting_ids=set();topics={};project_links=defaultdict(list)
        pushes=one(d,"select result from events where stage='push' and batch=?",batch)
        for r in c.execute('select id,project,version,state,refs from topics'):
            p=r['project'];i=r['id'];v=str(r['version'])+' '+r['state']
            links=[pair for k,h in json.loads(r['refs']).items() for pair in refs[k,h]]
            topics[i]=(p,links)
            was=one(d,'select ver from snapshots where p=? and item=?',p,i)
            watch(d,p,i,v,'新增主题',links,first)
            if not first and (not was or was[0]!=v):
                for s,t in links:
                    evt(d,(p,s,t),'主题',{'active':'已生效','candidate':'候选'}.get(r['state'],r['state']),i,i+v,1,batch=batch)
            cl=one(c,'select * from topic_cloud where id=?',i)
            if not cl or cl['flag'] or cl['version']!=r['version']:
                if p in GROUPS:
                    waiting_ids.update(t for _,t in links)
                    if pushes:
                        state=cl['flag'] if cl and cl['flag'] else '等待同步' if pushes[0]=='完成' else pushes[0]
                        for s,t in links:evt(d,(p,s,t),'云端',state,i,i+v+state,1,batch=batch)
            if cl:
                prev=one(d,'select ver from snapshots where p=? and item=?',p,'cloud/'+i)
                value=f"v{cl['version']} r{cl['rev']} "+(cl['flag'] or '正常')
                if not prev or prev[0]!=value:project_links[p]+=links
                watch(d,p,'cloud/'+i,value,publications.pop(i,None) or cl['flag'] or '同步状态确认',links,first)
        for p,g in GROUPS.items():
            i='map-'+g
            cl=one(c,'select * from topic_cloud where id=?',i)
            if cl:watch(d,p,i,f"v{cl['version']} r{cl['rev']} "+(cl['flag'] or '正常'),cl['flag'] or ('地图已发布' if publications.pop(i,None)=='写入并回读' else '地图已确认'),list({tuple(x) for x in project_links[p]}),first)
        for r in c.execute('select id,card,source,hash,state from supplements'):
            if r['id'] not in topics:continue
            p=topics[r['id']][0];links=refs[r['source'],r['hash']]
            watch(d,p,'补充/'+r['id']+'/'+r['card']+'/'+r['source'],r['state'],'待审补充' if r['state']=='pending' else '补充'+r['state'],links,first)
            if r['state']=='pending':waiting_ids.update(t for _,t in links)
        for r in pending:
            key=key_of(r);p,s,t=key;x=sources.get((s,t,p))
            def emit(name,res,detail='',k=''):
                evt(d,key,name,res,detail,k or res,1,batch=batch)
            close=bool(r['end'])
            if x:
                h=x['hash'];i=x['id']
                prev=one(d,"select k from events where p=? and s=? and t=? and stage='索引' order by seq desc limit 1",p,s,t)
                if not prev or prev[0]!=i+h:emit('索引','修订' if prev else '新增',i,i+h)
                if have_previews:
                    d.execute('delete from question_previews where p=? and s=? and t=?',key)
                job=one(c,'select * from jobs where id=? and hash=?',i,h)
                if not job and p.startswith('Other/'):
                    job=one(c,"select j.* from capture_origin o join jobs j on j.id=o.id where o.parent=? and o.hash=?",i,h)
                if job:
                    state=job['state']
                    if state in ('ready','retry','running'):
                        close=False
                        latest=one(d,"select result from events where stage='worker' order by seq desc limit 1")
                        if state=='ready' and latest and latest[0] in ('budget','disabled'):state=latest[0]
                    label={'ready':'排队','running':'处理中','retry':'等待重试','failed':'失败','done':'完成','skipped':'跳过','filtered':'过滤','budget':'额度或冷却中','disabled':'已关闭'}.get(state,state)
                    emit('提炼',label,f"{job['reason']} · 尝试 {job['tries']}",h+state+str(job['tries']))
                else:emit('模型','按规则不适用' if p.startswith('Other/') else '未入队')
                for card in c.execute('select distinct a.id,a.state,a.version from cards a join evidence e on e.id=a.id where e.source=? and e.hash=? and a.project=?',(i,h,p)):
                    emit('证据',card['state'],card['id'],card['id']+str(card['version']))
                if job and job['state']=='done' and job['reason']=='draft':
                    published=one(d,"select 1 from events where s=? and t=? and stage in ('知识','主题')",s,t)
                    if not published:emit('主题','未新增主题')
                if (DATA/'inbox'/f'{s}_{t}.json').exists() or t in waiting_ids:close=False
            elif r['end'] and not one(d,"select 1 from events where s=? and t=? and stage='备份' and result='重试耗尽'",s,t):
                close=False
                if now()-r['end']>600:emit('索引','等待来源')
            if not r['end'] and now()-r['at']>86400:
                emit('回答','结束记录缺失');close=True
            if close:d.execute('update turns set closed=? where s=? and t=? and closed=0',(now(),s,t))
            else:d.execute('update turns set closed=0 where s=? and t=? and closed!=0',(s,t))
def date(at):return datetime.datetime.fromtimestamp(at).date().isoformat()
def stats(d):
    sums=Counter()
    for r in d.execute('select * from turns'):
        key=(date(r['at']),r['p'],'','')
        sums[key+('轮次',)]+=1
        sums[key+(r['status'],)]+=1
    for r in d.execute('select u.*,t.at from usage_reviews u join turns t using(s,t,p)'):
        key=(date(r['at']),r['p'],r['id'],r['v'])
        sums[key+('使用记录',)]+=1
        if r['level']=='正文':sums[key+('主动展开正文',)]+=1
        sums[key+(r['rating'],)]+=1
    for r in d.execute('select * from changes'):sums[date(r['at']),r['p'],'','',r['kind']]+=1
    for r in d.execute("select at,p,stage,result from events where stage in ('草稿收集','草稿','备份','提炼','索引','同步','地图','隔离','worker','pull','push')"):
        sums[date(r['at']),r['p'],'','',r['stage']+' '+r['result']]+=1
    return sums
@quiet
def maintain():
    cleanup_previews()
    if not batch or not enabled('background'):return
    cutoff=now()-86400*max(1,int(options_diag()['days']))
    with contextlib.closing(open_db()) as d,d:
        d.execute('begin immediate')
        old=stats(d)
        d.execute('create temp table expired as select s,t from turns where closed>0 and closed<?',(cutoff,))
        for table in ('events','usage_reviews','turns'):
            d.execute(f'delete from {table} where (s,t) in (select s,t from expired)')
        d.execute("delete from events where s='' and at<?",(cutoff,))
        d.execute('delete from report_cursor where not exists(select 1 from turns where turns.s=report_cursor.s and turns.p=report_cursor.p)')
        for r in d.execute("select * from changes where at<?",(cutoff,)).fetchall():
            if not one(d,'select 1 from events where k=?',r['id']):d.execute('delete from changes where id=?',(r['id'],))
        remaining=stats(d)
        removed=old-remaining
        if remaining+removed!=old:raise ValueError('aggregate mismatch')
        for key,n in removed.items():
            d.execute('insert into daily_stats values(?,?,?,?,?,?) on conflict(day,p,item,v,metric) do update set n=n+excluded.n',(*key,n))

