"""One-shot global notices. All writes use the caller's diagnostics transaction."""
from collections import Counter
from contextlib import closing
import json,re,sqlite3
from base import DATA,now,one

def readers():
    return closing(sqlite3.connect((DATA/'knowledge.sqlite').as_uri()+'?mode=ro',uri=True,timeout=.05))

def prepare(d):
    # Keep a separate high-water mark. report_cursor is pruned when a chat expires.
    d.execute('''create table if not exists brief_progress(
        source text primary key, upto integer not null)''')
    d.execute('''create table if not exists brief_pending(
        source text, upto integer, line text not null, s text, t text, reserved integer,
        primary key(source,upto))''')
    if not one(d,'select 1 from brief_progress where source=?','checks'):
        d.execute("insert into brief_progress select 'checks',coalesce(max(seq),0) from events where p='全局'")
    if not one(d,'select 1 from brief_progress where source=?','batch'):
        with readers() as c:
            n=one(c,"select coalesce(max(id),0) from guide_runs where end is not null or phase='中断'")[0]
        d.execute('insert into brief_progress values(?,?)',('batch',n))

def describe(run,phase,modules,debug=True,ignored=(),reason=''):
    from guide_maintenance import classify,outcome
    docs={d['id']:d for m in modules for d in m.get('docs',[]) if d.get('id')}
    counts=Counter(d['result'] for d in docs.values())
    status=Counter(outcome(d) for d in docs.values())
    name=classify(None,run,phase,modules)
    parts=[f'知识更新　第 {run} 批',name]
    for k,label in [('首次生成','新增'),('正文更新','正文更新'),('仅摘要或依据','仅摘要或依据更新')]:
        if counts[k]:parts.append(f'{label} {counts[k]} 篇')
    report=0
    for group,labels in [('直接成功',['直接成功']),('自动修复成功',['自动修复成功']),('最终失败',['失败','自动重试']),('待确认',['待发布确认']),('待人工处理',['人工处理']),('未执行',['等待执行'])]:
        num=sum(status[x] for x in labels)
        if num:parts.append(f'{group} {num} 篇')
    if not docs and name=='完成':parts.append('资料无变化')
    for m in modules:
        if m.get('error') and debug and m.get('mid','')+'.@module' not in ignored:
            parts.append(m.get('module','模块')+' '+m['error'][:100])
        for d in m.get('docs',[]):
            k=d.get('id')
            if not k or k in ignored:continue
            state=outcome(d)
            if state=='直接成功' or (not debug and state!='人工处理'):continue
            fixes=[x for x in m.get('repairs',[]) if any(t.startswith(k+' / ') for t in x.get('targets',[]))]
            msg=k+' '+state
            if d.get('fromRun'):msg+='（源自第'+str(d['fromRun'])+'批）'
            if d.get('count'):msg+=' 连续'+str(d['count'])+'批'
            if fixes:
                msg+=f' 修正{len(fixes)}轮 '+('、'.join(fixes[0].get('findings',[]))[:80])
                if fixes[-1].get('evidence'):msg+=' 补充'+','.join(z.split('#')[-1] for z in fixes[-1]['evidence'][:2])
            if d.get('error'):msg+=' '+d['error'][:100]
            elif d.get('fixed'):msg+=' '+(d.get('priorReason','')[:72] if not fixes else '')+' 云端'+{'created':'已创建','updated':'已更新','unchanged':'已核对','recovered':'已回读'}.get(d.get('cloud'),'待确认')
            if state in ('自动重试','等待执行'):msg+=' 下批重试'
            if report<5:parts.append(msg)
            report+=1
    if report>5:parts.append(f'另 {report-5} 项见批次详情')
    if debug and '有章节需人工处理' in reason:parts.append('旧机制跳过 '+str(reason.count('有章节需人工处理'))+' 个模块')
    if name!='完成' and not report and not docs:parts.append('请查看更新任务')
    return ' · '.join(parts).replace('\n',' ').replace('\r',' ')


def queue(d,source,upto,line):
    d.execute("insert or ignore into brief_pending values(?,?,?,'','',0)",(source,upto,line))
    d.execute('update brief_progress set upto=? where source=?',(upto,source))

def collect_batches(d):
    mark=one(d,"select upto from brief_progress where source='batch'")[0]
    with readers() as c:
        rows=c.execute("select id,phase,end,reason from guide_runs where id>? order by id limit 12",(mark,)).fetchall()
        for run,phase,end,reason in rows:
            if end is None and phase!='中断':break
            records=c.execute('select data from guide_updates where run=? order by m',(run,)).fetchall()
            if not records and phase=='完成':  # Mirror-only operation
                d.execute("update brief_progress set upto=? where source='batch'",(run,))
                continue
            try:
                debug=one(c,"select v from meta where k='guide.debug'")
                ignored={x['doc'] for x in (json.loads(r[0]) for r in c.execute("select v from meta where k glob 'guide.issue.*'")) if x.get('ignored') and x['run']==run}
                line=describe(run,phase,[json.loads(row[0]) for row in records],not debug or debug[0]!='0',ignored,reason)
            except (ValueError,KeyError,TypeError,AttributeError):
                line=f'知识更新　第 {run} 批 · 统计异常，请查看更新任务'
            queue(d,'batch',run,line)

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
        queue(d,'checks',mark,'后台检查　'+line+' · 请查看运行总览')
    else:d.execute("update brief_progress set upto=? where source='checks'",(mark,))

def pending(d,s,t):
    if not one(d,"select 1 from sqlite_master where type='table' and name='brief_pending'"):return []
    return [r[0] for r in d.execute('select line from brief_pending where s=? and t=? order by source,upto',(s,t))]

def claim(d,s,t):
    # A crashed client cannot reserve notifications indefinitely.
    try:
        prepare(d)
        collect_checks(d)
        collect_batches(d)
    except sqlite3.Error:
        if not one(d,"select 1 from sqlite_master where type='table' and name='brief_pending'"):return []
    stamp=now()
    if not pending(d,s,t):
        d.execute("""update brief_pending set s=?,t=?,reserved=? where rowid in (
            select rowid from brief_pending where reserved=0 or reserved<=?
            order by source desc,upto limit 5)""",(s,t,stamp,stamp-1800))
    return pending(d,s,t)

def acknowledge(d,s,t,body):
    # Stop supplies only the delimited brief. A preview never consumes a claim.
    lines={x.strip() for x in body.splitlines()}
    for line in pending(d,s,t):
        if line in lines:
            d.execute('delete from brief_pending where s=? and t=? and line=?',(s,t,line))
        else:
            d.execute("update brief_pending set s='',t='',reserved=0 where s=? and t=? and line=?",(s,t,line))
