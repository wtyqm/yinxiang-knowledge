"""Version-bound decisions from the local dashboard only."""
from topics import *
from flow import TOOL
def pending(c,p=''):
    for r in c.execute("select * from topics where (?='' or project=?) order by stamp desc",(p,p)):
        k=r['id'];status=health(c,r);cl=cloud(c,k)
        def item(extra=None):
            refs=json.loads(r['refs']); members=json.loads(r['members'])
            text=r['summary'];kind='主题';card='';src=''
            if extra:
                card,src=extra['card'],extra['source']
                refs[src]=extra['hash'];members={card:0}
                text=json.loads(extra['payload'])['summary'];kind='补充'
            elif status=='review' and cl:
                text=cl['other'];kind='云端修订'
            quotes=[];valid=True;cv=[]
            for key in members:
                a=one(c,"select * from cards where id=? and project=?",key,r['project'])
                if not a or a['state'] not in ('candidate','verified','accepted'):valid=False;continue
                cv.append((key,a['version'],a['state']))
                for e in c.execute("select * from evidence where id=? and role in ('user','answer')",(key,)):
                    if e['source'] not in refs:continue
                    row=one(c,'select * from sources where id=? and hash=? and project=?',e['source'],e['hash'],r['project'])
                    if not row or e['quote'] not in row[e['role']]:valid=False;continue
                    quotes.append(dict(title=brief(row['title'],80),quote=clean(e['quote']),role='用户' if e['role']=='user' else '回答'))
            valid=valid and bool(quotes) and all(one(c,'select 1 from sources where id=? and hash=? and project=?',key,h,r['project']) for key,h in refs.items())
            allowed=valid and (status in ('active','candidate') if extra else status in ('candidate','review'))
            id=k+':'+card+':'+src
            v=digest(id,r['version'],status,refs,cv,text,quotes,dict(cl) if cl else None)
            last=one(c,'select action from capture_review where id=? and version=?',id,v)
            reason='缺少独立验证，确认后将按人工复核结果使用。' if allowed else '来源、版本或证据有冲突，请先核对原始资料。'
            if kind=='云端修订' and allowed:reason='云端内容有变化，请与本地原始依据核对后再采纳。'
            if extra and status=='candidate':reason='补充合并后仍需复核所在主题。'
            return dict(id=id,v=v,p=r['project'],title=r['title'],claim=clean(text),kind=kind,why=reason,proof=quotes,allowed=allowed,held=bool(last),status=status)
        if status not in ('active','rejected'):yield item()
        if status!='rejected':
            for a in c.execute("select * from supplements where id=? and state='pending'",(k,)):
                yield item(a)

def decide(c,d):
    import validation as v
    if v.enabled(c):return v.case_action(c,d)
    raise ValueError('复核模块尚未初始化')
def panel(c,p,jobs,turns):
    if not one(c,"select 1 from sqlite_master where name='capture_class'"):return {}
    import batches
    lanes=dict(c.execute('select id,lane from capture_class'))
    for j in jobs:j['lane']=lanes.get(j['id'],'history')
    daily,tokens=batches.spent(c,'daily')
    pilot,pt=batches.spent(c,'pilot')
    o=cfg()
    blocked=one(c,"select status from capture_batches where status in ('reserved','unknown','hold')")
    why='等待核对未结算的用量或异常批次。' if blocked else '今日次数已用完，额度恢复后继续。' if daily>=o['daily'] else '今日 Token 余额不足以开始下一批。' if o['tokens']-tokens<30000 else '提炼已暂停，请检查服务状态。' if int(get(c,'pause',0))>now() or not o['extract'] else ''
    history=get(c,'historyEnabled')=='1'
    items=list(pending(c,p))
    logrows=[dict(r) for r in c.execute("select title,stamp,action,project p from capture_review where (?='' or project=?) order by stamp desc limit 20",(p,p))]
    latest=[];progress={}
    for t in c.execute("select * from topics where (?='' or project=?) order by stamp desc",(p,p)):
        cl=cloud(c,t['id']);active=health(c,t)=='active'
        cloudstate='同步冲突，请核对云端' if cl and cl['flag'] else '已同步' if cl and cl['version']==t['version'] else '等待同步' if active else '仅本地'
        state='已生成正式主题，可自动引用' if active else '已拒绝收录' if t['state']=='rejected' else '待复核，暂停自动引用'
        latest.append(dict(title=t['title'],state=state,cloud=cloudstate,p=t['project']))
        if t['label'].startswith('历史经验'):
            state='历史经验，当前版本尚需核对'
            from validation import may_send
            if not may_send(c,t):cloudstate='试跑结果仅本地'
        for k in json.loads(t['refs']):progress.setdefault(k,state+' · '+cloudstate)
    for u in c.execute("select source from supplements where state='pending'"):
        progress[u[0]]='补充内容待复核，暂未合入正式主题。'
    for x in turns:
        for r in c.execute("select s.id,s.project,j.state from sources s left join jobs j on j.id=s.id where s.sid=? and s.tid=? and (s.project=? or s.kind='fragment') order by s.kind='fragment' desc",(x['s'],x['t'],x['p'])):
            k=r['id'];state=r['state']
            if k in progress:x['capture']=progress[k];break
            if state in ('ready','retry'):
                x['capture']='历史任务已登记，等待安排试跑或集中处理。' if lanes.get(k)=='history' and not history else why or '已排队，等待提炼。'
            elif state:x['capture']={'failed':'提炼失败，请查看队列原因。','running':'正在提炼。','done':'已处理，尚未生成独立主题。','skipped':'处理后未发现可复用结论。','filtered':'材料未通过安全检查。'}.get(state,'请核对处理状态。')
            else:x['capture']='未入队，尚未识别出可独立提炼的内容。'
            if state:break
    import vpanel
    return vpanel.decorate(c,p,turns,dict(why=why,history=history,items=items,log=logrows,latest=latest,pilot=pilot,pt=pt,remaining=max(0,o['daily']-daily),tokens=max(0,o['tokens']-tokens)))

