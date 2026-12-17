"""Certify accepted article revisions and resume legacy pending publication only."""
from guide_store import *
import guide_intake as intake

QUEUE='guide.recheck.'
def certify(c,g,sections):
    from dialog import verify_refs
    cache={}
    for sec in sections:
        fp,refs,why=verify_refs(c,g,sec,cache)
        if why:raise RuntimeError('复核期间依据变化')
        put(c,'guide.audited.'+g['id']+'/'+sec['key'],fp)
        c.execute('delete from meta where k=?',(QUEUE+g['id']+'/'+sec['key'],))

def inspect_section(c,m,g,sec,cache):
    facts={};reindex=False
    for r in c.execute("""select r.part,r.hash expected,p.kind,p.loc,p.hash indexed_hash
        from guide_refs r left join guide_parts p on p.id=r.part and p.m=?
        where r.id=? and r.section=? order by r.part""",(m['id'],g['id'],sec['key'])):
        key=r['part']
        if not r['loc']:raise ValueError('引用缺失')
        if r['kind'] not in ('code','doc'):
            if r['indexed_hash']!=r['expected']:raise ValueError('历史依据变化，需核对')
            facts[key]=(r['expected'],None)
            continue
        name=r['loc'].split('#')[0]
        token=m['id'],name
        if token not in cache:
            cache[token]=parts(m,c,only=name)
        part=cache[token].get(key)
        if r['indexed_hash']!=r['expected']:reindex=True
        if not part:raise ValueError('引用片段已移除')
        facts[key]=(r['expected'],part)
    if set(facts)!=set(sec['refs']) or not facts:raise ValueError('引用不完整')
    evidence={k:v for k,(_,v) in facts.items() if v}
    changed=reindex or any(v and v['hash']!=expected for expected,v in facts.values())
    sig=digest(m,sec,[(k,x,v['hash'] if v else None) for k,(x,v) in facts.items()])
    return sig,changed,evidence

def publish_pending(c,task):
    from guide_cloud import publish
    doc=task['doc']
    g=one(c,'select * from guides where id=?',doc)
    if g['version']!=task['v'] or g['state']=='published':
        with c:c.execute('delete from meta where k=?',('guide.publishcheck.'+doc,))
        return
    if doc in intake.reserved_docs(c,task['project']) or g['state']=='protected':raise ValueError('发布保护')
    if not schedule(c)['enabled'] or (DATA/'pause-refresh').exists():raise RuntimeError('已暂停')
    m=intake.modules(c)[task['m']]
    cache={}
    for s in json.loads(g['body']):
        if s['key'] in task.get('keys',[]):
            if inspect_section(c,m,g,s,cache)[1]:raise ValueError('发布前依据变化')
    outcomes={}
    publish(c,task['project'],outcomes=outcomes,targets={doc})
    if outcomes.get(doc) not in ('updated','unchanged','recovered','created'):raise ValueError('发布待确认')
    with c:c.execute('delete from meta where k=?',('guide.publishcheck.'+doc,))

def process(c):
    from guide_service import retry_time
    with c:
        c.execute("update guide_runs set phase='中断',end=? where end is null and reason like '章节复核 %'",(now(),))
    pending=[json.loads(v) for v, in c.execute("select v from meta where k glob 'guide.publishcheck.*'")]
    for task in pending:
        if not task.get('blocked') and now()>=task.get('after',0) and cfg()['sync'] and cfg()['write'] and now()>=int(get(c,'cooldown',0)):
            try:publish_pending(c,task)
            except Exception as e:
                when=retry_time(c,e)
                task.update(blocked=not bool(when),after=when,reason='等待重试' if when else '发布待确认')
                with c:put(c,'guide.publishcheck.'+task['doc'],pack(task))
