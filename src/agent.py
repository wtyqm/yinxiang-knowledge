"""Single instance login worker. Never keep decrypted NoteStore data in its heartbeat."""
import sys,os,msvcrt,subprocess,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from base import DATA,HERE,save,load,now,cfg
def next_wake(regular):
    # Wake on the module deadline as well as the regular queue heartbeat.
    import sqlite3,contextlib
    try:
        from guide_service import schedule,planned_time,get
        with contextlib.closing(sqlite3.connect((DATA/'knowledge.sqlite').as_uri()+'?mode=ro',uri=True,timeout=.2)) as c:
            s=schedule(c)
            if s['enabled']:
                deadline=max(planned_time(c,s),int(get(c,'guide.retry',0)))
                if now()<deadline<regular:return deadline
    except (sqlite3.Error,OSError,TypeError,ValueError,AttributeError):pass
    return regular
def loop():
    with (DATA/'agent.lock').open('a+b') as lock:
        lock.seek(0)
        try:msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        except OSError:return
        pid=os.getpid()
        while not (DATA/'stop-agent').exists():
            start=now()
            save(DATA/'heartbeat.json',dict(pid=pid,started=start,phase='running'))
            try:
                code=subprocess.run([Path(sys.executable).with_name('python.exe'),'-I','-X','utf8','-c','import sys,runpy;sys.path.insert(0,sys.argv.pop(1));runpy.run_module("kb",run_name="__main__")',HERE,'tick'],cwd=HERE,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=520,creationflags=0x08000000).returncode
            except Exception:code=-1
            due=next_wake(max(now()+30,start+max(int(cfg()['interval']),300)))
            save(DATA/'heartbeat.json',dict(pid=pid,started=start,completed=now(),code=code,phase='waiting',next=due))
            while now()<due and not (DATA/'stop-agent').exists():time.sleep(min(5,max(0,due-time.time())))
        save(DATA/'heartbeat.json',dict(pid=pid,phase='stopped'))
if __name__=='__main__':loop()

