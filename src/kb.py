import os,sys,time
if sys.argv[1:]==['hook'] and os.getenv('YX_HOOK_START_MS','').isdigit():
    print('YXSTEP python',max(0,int(time.time()*1000)-int(os.environ['YX_HOOK_START_MS'])),file=sys.stderr,flush=True)
from base import *
# The prompt bridge has a 1350 ms wall clock budget. Skip the background
# indexer, cloud synchronization and command parser on this exact entry.
if __name__=='__main__' and sys.argv[1:]==['hook']:
    try:
        from retrieve import hook
        with contextlib.closing(connect()) as database:hook(database)
    except Exception:sys.exit(1)
    sys.exit(0)
import argparse,msvcrt
from indexer import index,pull
from worker import run,ingest
from retrieve import hook,context
from sync import sync,probe
import topics as tp
import diagnostics as dg,observer as ob
def status(c):
    return dict(L3='paused',knowledgeMap=bool(get(c,'knowledgeMap')),maps=[dict(r) for r in c.execute("select id,version,flag from topic_cloud where id like 'map-%'")] if get(c,'topics') else [],topics=dict(c.execute('select state,count(*) from topics group by state')) if get(c,'topics') else {},topicCloud=one(c,'select count(*) from topic_cloud')[0] if get(c,'topics') else 0,agent=load(DATA/'heartbeat.json',{}),inventory=json.loads(get(c,'inventory','{}')),sources=[tuple(r) for r in c.execute('select kind,count(distinct guid),count(*) from sources group by kind')],
        cards=dict(c.execute('select state,count(*) from cards group by state')),jobs=dict(c.execute('select state,count(*) from jobs group by state')),cloudMode='project-notebooks',accountPinned=bool(get(c,'accountHash')),settings=cfg(),daily=dict(one(c,'select count(*) attempts,coalesce(sum(tokens),0) tokens from usage where day=?',day())),recent=[tuple(x) for x in c.execute("select datetime(stamp,'unixepoch','localtime'),kind,detail from events order by rowid desc limit 7")])
def validate(c):
    import validation
    if validation.enabled(c):return len(validation.scan(c))
def tick(c,o):
    ob.begin(c)
    for name,func in [('index',lambda:index(c)),('pull',None)]:
        if (name=='index' and not o['index']) or (name=='drafts' and not o['extract']):continue
        start=time.monotonic()
        if not func and (not o['sync'] or now()<int(get(c,'cooldown',0))):
            ob.phase(c,name,'冷却中' if o['sync'] else '已关闭',start);continue
        try:
            if func:result=func()
            else:
                with contextlib.closing(Wire(c)) as w:
                    if name=='pull':
                        historic=now()-int(get(c,'lastArchive',0))>=86400
                        result=pull(c,w,historic)
                        if historic:put(c,'lastArchive',now())


            log(c,name,result);c.commit();ob.phase(c,name,result,start)
        except Exception as e:
            c.rollback()
            if isinstance(e,TransportError) and len(e.args)>1 and e.args[1]:put(c,'cooldown',now()+int(e.args[1])+60)
            log(c,name+'-error',type(e).__name__);c.commit()
            ob.phase(c,name,'失败 '+type(e).__name__,start)
    ob.maintain()
    import guide_service
    guide_service.launch_due(c)
def main():
    if sys.argv[1:2]==['intake']:
        import guide_intake,base64
        try:
            if len(sys.argv)>2:
                x=json.loads(base64.b64decode(sys.argv[2],validate=True).decode('utf8'))
            else:x=json.loads(sys.stdin.buffer.read(65537).decode('utf-8-sig'))
            if not x.get('action','').startswith('intake_'):raise ValueError('无效操作')
            with contextlib.closing(connect()) as c:out(guide_intake.api(c,x,'Codex'))
        except (ValueError,RuntimeError) as e:
            out(dict(error=brief(str(e),200)));sys.exit(2)
        return
    parser=argparse.ArgumentParser()
    if sys.argv[1:]==['session-close']:
        import dialog
        with contextlib.closing(connect()) as c:dialog.close_turn(c,json.load(sys.stdin))
        return
    if sys.argv[1:2] and sys.argv[1] in ('session-select','session-resume','session-evidence'):
        import dialog
        parser.add_argument('command')
        parser.add_argument('arg',nargs='?',default='')
        for flag in ('turn','topic','project','reason','proof','section','scope'):
            parser.add_argument('--'+flag,default='')
        parser.add_argument('--full-review',action='store_true')
        parser.add_argument('--offset',type=int,default=0)
        parser.add_argument('--limit',type=int,default=20)
        with contextlib.closing(connect()) as c:dialog.cli(c,parser.parse_args())
        return
    parser.add_argument('command',choices='brief diagnostics status index history pull probe sync tick run search card source hook check enable disable resolve retry review rebuild topics topic approve-topic reject-supplement activate-topics map decisions activate-map'.split())
    parser.add_argument('arg',nargs='?',default='')
    parser.add_argument('--project',default='ProjectW')
    parser.add_argument('--state',choices=('accepted','verified','rejected','superseded','candidate','deleted'))
    parser.add_argument('--use-remote',action='store_true')
    parser.add_argument('--limit',type=int,default=6)
    parser.add_argument('--add',default='')
    a=parser.parse_args()
    cmd=a.command
    if cmd in ('approve-topic','reject-supplement','resolve'):raise SystemExit('人工复核请使用本机知识库调试中心。')
    if cmd=='brief':
        from usage_report import preview
        try:print(preview(a.arg))
        except ValueError as error:raise SystemExit(str(error))
        return
    if cmd=='diagnostics':
        o=dg.options_diag()
        if a.arg:
            k,flag=a.arg.split('=')
            if k not in dg.DEFAULT or flag not in ('on','off') or type(dg.DEFAULT[k])!=bool:raise ValueError('switch')
            o[k]=flag=='on'
            dg.D.mkdir(parents=True,exist_ok=True);save(dg.D/'options.json',o)
        out(o);return
    c=connect()
    if cmd in ('search','map','topics','topic','card','decisions','review','check'):
        from guide_search import catalog
        import dialog
        with c:
            if not dialog.enabled() and os.getenv('CODEX_THREAD_ID'):raise SystemExit('会话保护暂停')
            dialog.local_cli(c,a.project)
            return catalog(c,a)
    if cmd in ('run','resolve','activate-map','activate-topics','retry','sync') or (cmd=='enable' and a.arg=='extract'):
        out('L3 已暂停。请在知识中心操作 L1、L2。');return
    if cmd=='hook': 
        hook(c);return
    if cmd in ('status','search','card','source','check','review','topics','topic','map','decisions'):
        if cmd=='status':out(status(c))
        elif cmd=='source':
            r=one(c,'select * from sources where project=? and id=?',a.project,a.arg)
            if r:
                out(dict(r));dg.opened(a.project,cmd,r['id'],r['hash'][:12],'来源')
        return
    with (DATA/'worker.lock').open('a+b') as lock:
        lock.seek(0)
        try:msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        except OSError:out('worker busy');return
        init(c)
        from flow import setup
        setup(c)
        import validation

        if cmd!='tick':ob.begin(c)
        if cmd=='activate-map':
            if not get(c,'topics'):raise ValueError('activate topics first')
            put(c,'knowledgeMap','1')
        elif cmd=='activate-topics':
            tp.setup(c);put(c,'topics','1')
        elif cmd in ('approve-topic','reject-supplement'):
            from topic_sync import review_topic
            if cmd=='reject-supplement' and (not a.add or a.use_remote):raise ValueError('missing card')
            review_topic(c,a.project,a.arg,a.use_remote,a.add,cmd=='reject-supplement')
        elif cmd in ('enable','disable'):
            if a.arg not in ('index','context','shadow','write','extract','sync'):raise ValueError('switch')
            save(DATA/'settings.json',cfg()|{a.arg:cmd=='enable'})
        elif cmd=='rebuild':
            with c:
                c.execute('delete from search')
                c.execute("insert into search(id,title,body) select id,title,user||char(10)||answer from sources")
            out(one(c,'select count(*) from search')[0])
        elif cmd=='index':out(index(c))
        elif cmd=='tick':tick(c,cfg())
        elif cmd=='retry':
            c.execute("update jobs set state='ready',due=0,tries=0 where state='failed' and id=?",(a.arg,))
        elif cmd=='resolve':
            r=one(c,"select * from cards where id=? and project=? and state!='deleted'",a.arg,a.project)
            if not a.state or not r:raise ValueError('unknown')
            if a.state in ('accepted','verified') and not one(c,'select 1 from evidence e join sources s on e.source=s.id and s.hash=e.hash where e.id=?',a.arg):raise ValueError('no source')
            alt={}
            if a.use_remote:
                ref=one(c,'select other from remote where id=?',a.arg)
                if not ref or not ref['other']:raise ValueError('no conflict version')
                fields=dict(line.split(' ',1) for line in ref['other'].splitlines() if ' ' in line)
                if not fields.get('结论','').strip():raise ValueError('review remote formatting')
                alt=dict(claim=fields['结论'],reason=fields.get('理由',''),title=fields.get('主题',r['title']),scope=fields.get('范围',''))
            change(c,a.arg,a.state,owner='approved',verification='human' if a.state=='verified' else r['verification'],**alt)
        elif cmd=='run':out(run(c,limit=min(a.limit,5)))
        else:
            if not cfg()['sync']:return
            with contextlib.closing(Wire(c)) as w:
                if cmd=='probe':out(probe(c,w))
                elif cmd=='sync':out(sync(c,w,min(30,a.limit)))
                else:out(pull(c,w,cmd=='history'))
        c.commit()
        if cmd!='tick':ob.phase(c,cmd,'完成',time.monotonic())
if __name__=='__main__':
    try:main()
    except Exception as e:
        if 'hook' in sys.argv:sys.exit(1)
        if 'hook' not in sys.argv:
            print('Knowledge operation failed:',type(e).__name__,e.args[0] if isinstance(e,TransportError) else '',file=sys.stderr);sys.exit(1)
