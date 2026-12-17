from base import *
import diagnostics as dg
from collections import Counter
uid=r'[a-fA-F0-9-]{36}'
marker=re.compile(r'<!--\s*codex-yx-backup:('+uid+')/('+uid+r')\s*-->')
def drop(c,ids):
    for id in ids:
        c.execute('delete from search where id=?',(id,))
        c.execute('delete from sources where id=?',(id,))
        c.execute('delete from jobs where id=?',(id,))

def update(c,g,stamp,kind,rows):
    prev=dict(c.execute('select id,hash from sources where guid=?',(g,)))
    if g==DENY:rows=[]
    for p,b,sid,tid,title,u,a,priority in rows:
        raw=a;a=dg.strip(a,tid)
        if raw!=a:priority=rank(u,a)
        title,u,a=brief(title,150),clean(u),clean(a)
        if not (a or u):continue
        k=digest(g,sid,tid)[:24];h=digest(p,title,u,a)
        old=prev.pop(k,None)
        if old==h:continue
        if old:drop(c,[k])
        c.execute('insert into sources values(?,?,?,?,?,?,?,?,?,?,?,?,?)',(k,p,kind,b,g,sid,tid,title,u,a,h,stamp,priority))
        c.execute('insert into search values(?,?,?)',(k,title,u+'\n'+a))
    drop(c,prev)
    c.execute('replace into files values(?,?,?)',(g,stamp,kind))
def rank(u,a):
    if len(a)<85 or re.search(r'(?i)^(?:/compact|/status|查看印象笔记绑定)',u):return 0
    if re.search('同意|就按|决定采用|选择方案|开始实施|明确采纳',u):return 85
    if re.search('根因|调用链|源码|复测|已验证|验证通过|实测|复现步骤|决策',a):return 74
    return 45 if len(a)>300 else 0
def mirrors(g,b,raw,project):
    m=re.match(r'<!-- codex-yx-plan-length:(\d+) -->\r?\n',raw)
    if m:raw=raw[m.end():].encode('utf-16-le')[int(m[1])*2:].decode('utf-16-le')
    pos=0
    for m in marker.finditer(raw):
        sid,tid=m.groups();s=raw[pos:m.start()];pos=m.end()
        if sid not in b or b[sid]['note_guid']!=g:continue
        z=b[sid];p=project[sid]
        _,f,u=s.partition('**用户**')
        if not f:continue
        u,_,a=u.partition('**Codex**')
        a=re.split(r'\n\*\*(?:附件|Codex 生成文件|历史附件)\*\*',a)[0]
        a=dg.strip(a,tid)
        yield p,z.get('notebook_guid',''),sid,tid,z['note_title'],u,a,rank(u,a)
    for k,x in load(ROOT/f'plans/notes/{g}.json',{}).items():
        sid=k.split('/')[0]
        if sid not in b or b[sid]['note_guid']!=g or x.get('pending'):continue
        yield project[sid],b[sid].get('notebook_guid',''),sid,x['turn']+'/plan/'+k,x['title'],'',x['markdown'],90
def index(c):
    b=load(ROOT/'bindings.json');pr={s:binding(s,z) for s,z in b.items()}
    seen=set();stat=Counter();filemap=dict(c.execute('select guid,stamp from files'))
    for sid,z in b.items():
        g=z['note_guid']
        if not re.fullmatch(uid,g) or g==DENY or not re.fullmatch(uid,sid):continue
        seen.add(g);path=ROOT/f'mirrors/{g}.md'
        if not path.exists():
            stat['remote_only' if filemap.get(g,'').startswith('net') else 'missing']+=1
            if g in filemap and not filemap[g].startswith('net'):update(c,g,'missing','mirror',[])
            continue
        plan=ROOT/f'plans/notes/{g}.json'
        stamp=f"v4:{pr[sid]}:{path.stat().st_mtime_ns}:{plan.stat().st_mtime_ns if plan.exists() else 0}"
        if filemap.get(g)==stamp:stat['cached']+=1;continue
        try:
            rows=list(mirrors(g,b,path.read_bytes().decode('utf-8-sig'),pr))
            with c:update(c,g,stamp,'mirror',rows)
            stat['indexed' if rows else 'unmatched']+=1
        except (ValueError,KeyError,UnicodeError):stat['damaged']+=1
    for g, in c.execute("select guid from files where kind in ('mirror','archive')").fetchall():
        if g not in seen:
            if filemap.get(g)!='removed':stat['removed']+=1
            update(c,g,'removed','mirror',[])
    stat['bound']=len(b);stat['unbound_files']=len({f.stem for f in (ROOT/'mirrors').glob('*.md')}-seen)
    put(c,'inventory',json.dumps(stat));c.commit()
    return stat
def splittext(t):
    buf=''
    for line in t.splitlines():
        if len(buf)+len(line)>1150 and buf:
            yield buf;buf=''
        while len(line)>1600:
            i=max(950,line.rfind('。',950,1500)+1);yield line[:i];line=line[i:]
        buf+=line+'\n'
    if buf:yield buf
def pull(c,w,history=False):
    b=load(ROOT/'bindings.json')
    todo={v['note_guid']:(sid,v) for sid,v in b.items() if not (ROOT/f"mirrors/{v['note_guid']}.md").exists()}
    stat=Counter()
    for book in ([MAN]+sorted({v['notebook_guid'] for sid,v in todo.values() if v.get('notebook_guid') in books()} if history else set())):
        items=w.call('list',book)
        kind='manual' if book==MAN else 'archive'
        valid=set()
        for m in items:
            g=m['id']
            if g==DENY:stat['excluded']+=1;continue
            if book!=MAN and (g not in todo or todo[g][1]['notebook_guid']!=book):continue
            valid.add(g)
            stamp='net4:'+str(m['rev'])
            if one(c,'select 1 from files where guid=? and stamp=?',g,stamp):
                stat[kind+'_cached']+=1;continue
            x=w.call('get',book,id=g)
            if 'body' not in x:
                stat['unreadable']+=1
                continue
            t=clean(plain(x['body']))
            p,sid=('ProjectW','manual') if book==MAN else (binding(*todo[g]),todo[g][0])
            rows=[]
            headers=list(re.finditer(r'(?m)^.{0,180}\[([0-9-]{10} [0-9:]{8})\]\n用户\n',t))
            matches=list(marker.finditer(t))
            if matches and book!=MAN:
                pos=0
                for v in matches:
                    s=t[pos:v.start()];pos=v.end()
                    if v[1]!=sid:continue
                    u,_,a=re.sub(r'^.*?用户\s*','',s,count=1,flags=re.S).partition('\nCodex')
                    rows.append((p,book,sid,v[2],m['title'],u,a,rank(u,a)))
            elif headers and book!=MAN and not t[:headers[0].start()].strip():
                for i,v in enumerate(headers):
                    turn=t[v.end():headers[i+1].start() if i+1<len(headers) else None]
                    u,sep,a=turn.partition('\nCodex\n')
                    if not sep:u,a='',turn
                    rows.append((p,book,sid,'time-'+v[1]+'-'+str(i),m['title'],u,a,rank(u,a)))
            else:
                for i,s in enumerate(splittext(t)):
                    rows.append((p,book,sid,'section-'+str(i),m['title'],'',s,100 if book==MAN else 42))
            with c:update(c,g,stamp,kind,rows)
            stat[kind]+=1
            if stat[kind]%20==0:out(dict(progress=dict(stat)))
        for g, in c.execute('select distinct guid from sources where book=? and kind=?',(book,kind)).fetchall():
            if g not in valid:
                update(c,g,'missing',kind,[])
                stat['removed']+=1
        c.commit()
    put(c,'pulled',now());c.commit();return stat
