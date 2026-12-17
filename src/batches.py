"""Transactional admission; no blind retry of an unknown request."""
from flow import *
def spent(c,mode):
    if mode=='pilot':
        n,t=one(c,"select coalesce(sum(attempts),0),coalesce(sum(input+output),0) from capture_batches where mode='pilot'")
        return n,t
    return tuple(one(c,"select count(*),coalesce(sum(tokens),0) from usage where day=?",day()))
def budget(c,mode,o):
    n,t=spent(c,'daily')
    left=o['daily']-n; tokens=o['tokens']-t
    if mode=='pilot':
        cnt,amount=spent(c,mode)
        if get(c,'pilotOpen')!='1':return 0,0
        if get(c,'pilotSeparate')=='1':
            left,tokens=12,150000
        return min(left,12-cnt),min(tokens,150000-amount)
    return left,tokens

def reserve(c,ids,limit,mode,o):
    from worker import prepare,unsafe
    c.execute('begin immediate')
    try:
        left,tokens=budget(c,mode,o)
        if not o['extract'] or left<1 or tokens<30000 or int(get(c,'pause',0))>now():return 'budget'
        if one(c,"select 1 from capture_batches where status in ('reserved','unknown','hold')"):return 'reconcile'
        if mode=='pilot' and not ids:return 'idle'
        hist=get(c,'historyEnabled')=='1'
        q="""select s.*,coalesce(m.lane,'history') lane from jobs j join sources s on j.id=s.id and j.hash=s.hash
           left join capture_class m on m.id=s.id and m.hash=s.hash
           where j.state in ('ready','retry') and j.due<=? and s.guid!=?"""
        args=[now(),DENY]
        if ids:q+=' and s.id in ('+','.join('?'*len(ids))+')';args+=list(ids)
        rows=c.execute(q+' order by s.rank desc,j.tries,s.tid desc',args).fetchall()
        if mode=='pilot':
            rows=sorted([r for r in rows if r['lane']=='history'],key=lambda x:ids.index(x['id']))
        else:
            history=[r for r in rows if r['lane']=='history'] if hist else []
            daily=[r for r in rows if r['lane']=='daily']
            slot=spent(c,'daily')[0]%4
            if history and (not daily or slot==3):
                projects=sorted({r['project'] for r in history})
                prev=get(c,'historyLast')
                target=next((p for p in projects if p>prev),projects[0])
                rows=[r for r in history if r['project']==target]
                if daily:limit=1
            else:
                rows=daily
                if history:limit=min(limit,3-slot)
        batch=[];src={};sessions=set()
        for r in rows:
            if len(batch)>=min(4,limit,left):break
            if batch and r['project']!=next(iter(src.values()))['project']:continue
            if r['sid']!='manual' and r['sid'] in sessions:continue
            x=prepare(c,r)
            if not safe(str(x)) or unsafe.search(str(x)):
                c.execute("update jobs set state='filtered',reason='unsafe' where id=?",(r['id'],));continue
            batch.append(x);src[r['id']]=r;sessions.add(r['sid'])
        if not batch:return 'idle'
        b=uuid.uuid4().hex
        for k in src:
            c.execute("update jobs set state='running',tries=tries+1,due=?,reason='reserved' where id=?",(now()+360,k))
            if mode!='pilot' or get(c,'pilotSeparate')!='1':
                c.execute('insert into usage values(?,?,0,?)',(day(),k,b))
        c.execute("insert into capture_batches values(?,?,?,?,?,null,null,'reserved',?,?)",(b,mode,day(),now(),len(src),json.dumps({k:r['hash'] for k,r in src.items()}),json.dumps([left,tokens])))
        if mode!='pilot' and r['lane']=='history':put(c,'historyLast',r['project'])
        return b,batch,src
    except Exception:
        c.rollback();raise
    finally:c.commit()

def run(c,ids=None,limit=4,mode='daily'):
    import worker
    o=cfg()
    plan=reserve(c,ids,limit,mode,o)
    if isinstance(plan,str):return plan
    b,batch,src=plan
    worker.meter=None
    try:result,tokens,status=worker.cli(batch,o)
    except Exception as e:result,tokens,status={},0,type(e).__name__
    meter=worker.meter
    unknown=not meter or sum(meter)!=tokens or tokens<=0
    info={}
    with c:
        c.execute('begin immediate')
        state='unknown' if unknown else 'hold' if status!='ok' else 'complete'
        for i,(k,s) in enumerate(src.items()):
            reason='missing' if status=='ok' else status
            if unknown:reason='unknown'
            elif k in result and status=='ok':
                c.execute('savepoint ingestion')
                try:
                    if not one(c,'select 1 from sources where id=? and hash=?',k,s['hash']):reason='obsolete'
                    else:reason=record(c,s,result[k])
                except Exception:
                    c.execute('rollback to ingestion');reason='invalid'
                c.execute('release ingestion')
            if reason=='review_scope':state='hold'
            job=one(c,'select tries from jobs where id=?',k)
            done=reason in ('done','skipped','obsolete')
            outcome=reason if done else 'failed' if unknown or reason=='review_scope' or (job and job[0]>=4) else 'retry'
            c.execute('update jobs set state=?,due=?,reason=? where id=? and hash=?',(outcome,now()+600,reason,k,s['hash']))
            c.execute('update usage set tokens=?,result=? where job=? and result=?',(tokens if i==0 else 0,reason,k,b))
            info[k]=reason
        c.execute("update capture_batches set input=?,output=?,status=? where id=?",(*(meter or (None,None)),state,b))
        if state!='complete' or spent(c,'pilot')[0]>=12 or spent(c,'pilot')[1]>120000:put(c,'pilotOpen','0')
    return dict(result=info,tokens=tokens,status=status,account=state)

