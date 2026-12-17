"""Expose a grounded card even if generated prose did not meet long topic thresholds."""
from topics import *
def materialize(c,k):
    x=one(c,"select * from cards where id=? and state in ('candidate','verified','accepted')",k)
    if not x or x['project'] not in GROUPS:return
    if one(c,'select 1 from supplements where card=?',k):return
    current=one(c,"select t.* from topics t,json_each(t.members) a where a.key=? order by t.stamp desc limit 1",k)
    if current:return
    if x['state']=='accepted' and x['scope'] in ('本轮选择','仅本项目的该项选择'):return
    refs={r['source']:r['hash'] for r in c.execute("select e.* from evidence e join sources s on e.source=s.id and e.hash=s.hash and s.project=? where e.id=? and e.role in ('user','answer') and s.guid!=?",(x['project'],k,DENY))}
    if not refs or not all(trusted(a) for a in [x['title'],x['claim']]):return
    approved=x['state']=='verified' and x['verification']=='source' and one(c,'select 1 from proof where id=?',k)
    label='源码定位' if approved else '待核实'
    store_topic(c,digest('local-card',k)[:12],x['project'],x['title'],x['title'],label,x['claim'],[['适用范围',x['scope'] or '仅原任务'],['证据说明',x['reason'] or label]],refs,{k:x['version']},[],'active' if approved else 'candidate')

def catchup(c):
    for x in c.execute("""select distinct a.id from cards a join evidence e using(id)
         join capture_batches b on instr(b.items,e.source)>0 where a.state='candidate'""").fetchall():
        materialize(c,x[0])

