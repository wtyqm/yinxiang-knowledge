from validation import *
def trace(c,p,s,t):
    if not enabled(c):return []
    return [dict(action=x['action'],detail=(t[0]+'。' if (t:=one(c,'select title from topics where id=?',x['id'].partition(':')[0])) else '')+x['detail'],owner=name(x['owner'])) for x in c.execute('select * from v_use where task=? and sid=? and tid=? order by stamp desc',(p,s,t))]
def decorate(c,p,turns,d):
    if not enabled(c):return d
    from verify_ai import totals,FOLLOWUP
    raw={x['id']:x for x in d['items']}
    items=[]
    for z in c.execute("select * from v_items where (?='' or p=?) and mode!='closed' order by stamp desc,title",(p,p)):
        x=raw.get(z['id'])
        if not x:continue
        a=one(c,"select result from v_ai where id=? and version=? order by stamp desc limit 1",z['id'],z['version'])
        finding=json.loads(a[0])['finding'] if a else ''
        mode=z['mode'];grade=z['grade'];why=z['why']
        if one(c,"select 1 from v_runs where state='reserved' and instr(keys,?)",'"'+z['id']+'"'):mode='queued'
        if x['status'] in ('stale','unavailable','review','conflict') and mode not in ('paused','reject','hold','unknown'):
            mode='paused';grade='lead';why='来源或版本变化，等待重新校验。'
        page=one(c,'select * from v_pages where id=? and version=?',z['id'],z['version'])
        title=z['title']
        if z['kind']=='补充':
            card=one(c,'select title from cards where id=? and project=?',z['id'].split(':')[1],z['p'])
            if card and card[0] and card[0]!=title:title+=' · '+brief(card[0],46)
        if page and health(c,topic(c,page['k']))!='active' and mode=='done':
            mode='paused';grade='lead';why='历史部分有新反例或依赖变化，暂停引用。'
        items.append(dict(p=z['p'],title=title,id=z['id'],v=z['version'],kind=z['kind'],status=mode,mode=MODE.get(mode,mode),grade=LABEL[grade],why=why,proof=x['proof'],claims=compact(c,z),finding=finding,cloud='试跑结果仅本地' if page and not page['export'] else '已有云端版本' if cloud(c,z['k']) else '仅本地',stamp=z['stamp']))
    d['items']=items;d['meter']=totals(c);d['pilotState']=get(c,'verifyPilot','closed')
    d['followup']=totals(c,FOLLOWUP)
    d['followupState']=get(c,'verifyFollowup','closed')
    d['audit']=[dict(title=r['title'],p=r['p'],stamp=r['stamp'],actor=r['actor'],scope='、'.join(dict.fromkeys(v[0] for v in c.execute("select scope from v_claims where id=? and version=? and grade=?",(r['id'],r['version'],r['grade'])))) or '限原始证据版本',prev=LABEL.get(r['prev'],'首次检查'),grade=LABEL[r['grade']],why=r['reason']) for r in c.execute("select v.*,i.p,i.title from v_changes v join v_items i using(id) where (?='' or i.p=?) order by v.seq desc limit 50",(p,p))]
    status={x['k']:x for x in c.execute('select * from v_pages')}
    for a,t in zip(d['latest'],c.execute("select * from topics where (?='' or project=?) order by stamp desc",(p,p))):
        if t['id'] in status:
            a['state']='历史经验 · 仅供回顾' if health(c,t)=='active' else '暂停引用'
            if not status[t['id']]['export']:a['cloud']='试跑结果仅本地'
        elif health(c,t)=='active':a['state']='历史经验 · 限旧资料场景' if history(t) else '源码定位 · 含历史经验' if mixed(t) else '已核对 · 限原适用范围'
        elif t['state']=='candidate':a['state']='待验证线索 · 不作事实引用'
        elif health(c,t)=='stale':a['state']='依据变化 · 暂停引用'
    return d

