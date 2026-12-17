"""One-shot global notices. All writes use the caller's diagnostics transaction."""
from collections import Counter
import re,sqlite3
from base import now,one

def prepare(d):
    # Keep a separate high-water mark. report_cursor is pruned when a chat expires.
    d.execute('''create table if not exists brief_progress(
        source text primary key, upto integer not null)''')
    d.execute('''create table if not exists brief_pending(
        source text, upto integer, line text not null, s text, t text, reserved integer,
        primary key(source,upto))''')
    if not one(d,'select 1 from brief_progress where source=?','checks'):
        d.execute("insert into brief_progress select 'checks',coalesce(max(seq),0) from events where p='全局'")

def queue_check(d,upto,line):
    d.execute("insert or ignore into brief_pending values(?,?,?,'','',0)",('checks',upto,line))
    d.execute('update brief_progress set upto=? where source=?',(upto,'checks'))

def collect_checks(d):
    mark=one(d,"select upto from brief_progress where source='checks'")[0]
    warnings=Counter()
    for seq,stage,result,detail in d.execute("""select seq,stage,result,detail from events
            where p='全局' and s='' and seq>? order by seq limit 300""",(mark,)):
        mark=seq
        if stage not in ('index','pull','worker'):continue
        label={'index':'索引','pull':'云端读取','worker':'提炼'}[stage]
        if re.search('失败|错误|异常|超时|failed|error|timeout',result or '',re.I):
            warnings[label+'失败']+=1
        elif stage in ('index','pull'):
            for k,n in re.findall(r'(?:^|\s)(missing|unmatched|damaged|unreadable)=(\d+)(?=\s|$)',detail or ''):
                if int(n)>0:warnings[label+'异常']+=1;break
    if warnings:
        line='、'.join(k+(f' ×{n}' if n>1 else '') for k,n in warnings.items())
        queue_check(d,mark,'后台检查　'+line+' · 请查看运行总览')
    else:d.execute("update brief_progress set upto=? where source='checks'",(mark,))

def pending(d,s,t):
    if not one(d,"select 1 from sqlite_master where type='table' and name='brief_pending'"):return []
    # Old installations can still have reserved batch notices. Only deliver checks.
    return [r[0] for r in d.execute("select line from brief_pending where source='checks' and s=? and t=? order by upto",(s,t))]

def claim(d,s,t):
    # A crashed client cannot reserve notifications indefinitely.
    try:
        prepare(d)
        collect_checks(d)
    except sqlite3.Error:
        if not one(d,"select 1 from sqlite_master where type='table' and name='brief_pending'"):return []
    stamp=now()
    if not pending(d,s,t):
        d.execute("""update brief_pending set s=?,t=?,reserved=? where rowid in (
            select rowid from brief_pending where source='checks' and (reserved=0 or reserved<=?)
            order by upto limit 5)""",(s,t,stamp,stamp-1800))
    return pending(d,s,t)

def acknowledge(d,s,t,body):
    # Stop supplies only the delimited brief. A preview never consumes a claim.
    lines={x.strip() for x in body.splitlines()}
    for line in pending(d,s,t):
        if line in lines:
            d.execute("delete from brief_pending where source='checks' and s=? and t=? and line=?",(s,t,line))
        else:
            d.execute("update brief_pending set s='',t='',reserved=0 where source='checks' and s=? and t=? and line=?",(s,t,line))
