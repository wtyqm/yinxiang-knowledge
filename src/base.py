import sys,os,json,re,sqlite3,hashlib,time,datetime,subprocess,shutil,uuid,contextlib
from pathlib import Path
from html.parser import HTMLParser
HERE=Path(__file__).resolve().parent
ROOT=Path(os.getenv("CODEX_YINXIANG_BACKUP_HOME") or Path.home()/"Documents/Codex/.yinxiang-auto-backup").resolve()
DATA=ROOT/'knowledge'
DATA.mkdir(exist_ok=True,parents=True)
MAN='a36b8cd4-4c44-478d-bf19-505ed3c74402'
DENY='afab2641-d0d3-40ee-9359-4e1b331732c9'
def load(path,default=None):
    return json.loads(path.read_text(encoding='utf-8-sig')) if path.exists() else default
def save(path,x):
    tmp=path.with_suffix('.'+uuid.uuid4().hex+'.tmp')
    tmp.write_text(json.dumps(x,ensure_ascii=False,indent=2),'utf8')
    tmp.replace(path)
def digest(*ss):
    return hashlib.sha256(json.dumps(ss,ensure_ascii=False).encode()).hexdigest()
def now():return int(time.time())
def out(obj):print(json.dumps(obj,ensure_ascii=False),flush=True)
def day():return datetime.date.today().isoformat()
options=dict(index=True,extract=True,sync=True,context=False,shadow=True,write=False,pilot=10,daily=20,tokens=500000,interval=600,model='gpt-6.3-astra',effort='medium')
def cfg():return options|load(DATA/'settings.json',{})
def defer_hook_checkpoint(connection):
    # Hook writes remain synchronous. Avoid a second disk flush to copy
    # WAL pages into the main DB on every short-lived prompt process.
    # Ordinary connections and SQLite auto-checkpoints still consolidate.
    if sys.argv[1:]==['hook'] and hasattr(sqlite3,'SQLITE_DBCONFIG_NO_CKPT_ON_CLOSE'):
        try:
            connection.setconfig(sqlite3.SQLITE_DBCONFIG_NO_CKPT_ON_CLOSE,True)
            # Only this process: let the regular 10-minute worker checkpoint
            # the WAL first. Retain a finite fallback if that worker is down.
            connection.execute('pragma wal_autocheckpoint=8192')
        except sqlite3.Error:pass

def connect():
    c=sqlite3.connect(DATA/'knowledge.sqlite',timeout=.06 if 'hook' in sys.argv else 8)
    defer_hook_checkpoint(c)
    c.row_factory=sqlite3.Row
    return c
def init(c):
    c.executescript("""
    pragma journal_mode=wal;
    create table if not exists sources(id text primary key,project text,kind text,book text,guid text,sid text,tid text,title text,user text,answer text,hash text,stamp text,rank int);
    create index if not exists link on sources(guid);
    create virtual table if not exists search using fts5(id unindexed,title,body,tokenize='trigram');
    create table if not exists files(guid text primary key,stamp text,kind text);
    create table if not exists jobs(id text primary key,hash text,state text,tries int default 0,due int default 0,reason text default '');
    create table if not exists cards(id text primary key,project text,type text,title text,claim text,reason text,scope text,state text,implementation text,verification text,version int,owner text,stamp int);
    create table if not exists evidence(id text,source text,hash text,role text,quote text,primary key(id,source,role,quote));
    create index if not exists evidence_link on evidence(source);
    create table if not exists revisions(id text,version int,body text,stamp int);
    create table if not exists seen(sid text,id text,version int,primary key(sid,id));
    create table if not exists remote(id text primary key,guid text unique,rev int,base text,version int,dirty int,other text);
    create table if not exists meta(k text primary key,v text);
    create table if not exists usage(day text,job text,tokens int,result text);
    create table if not exists proof(id text primary key,path text,symbol text,sha text);
    create table if not exists relations(src text,dst text,primary key(src,dst));
    create table if not exists events(stamp int,kind text,detail text);
    """)
def get(c,k,default=''):
    r=c.execute('select v from meta where k=?',(k,)).fetchone()
    return r[0] if r else default
def put(c,k,v):c.execute('replace into meta values(?,?)',(k,str(v)))
def log(c,k,d):c.execute('insert into events values(?,?,?)',(now(),k,str(d)[:200]))
def one(c,q,*p):return c.execute(q,p).fetchone()
def history(c,r):
    c.execute('insert into revisions values(?,?,?,?)',(r['id'],r['version'],json.dumps(dict(r),ensure_ascii=False),now()))
def change(c,key,state,**fields):
    r=one(c,'select * from cards where id=?',key)
    if not r or r['state']=='deleted' or (not fields and state==r['state']):return
    history(c,r)
    for k,v in fields.items():
        assert k in ('claim','title','scope','reason','owner','implementation','verification')
        c.execute(f'update cards set {k}=? where id=?',(v,key))
    c.execute('update cards set state=?,version=version+1,stamp=? where id=?',(state,now(),key))

def normalize(p):return os.path.normcase(os.path.normpath(p)) if p else ''
def scope(cwd,sid=''):
    p=normalize(cwd)
    if not p:return ''
    items=[(len(d),item['name']) for item in load(ROOT/'project-bindings.json',{}).get('projects',[]) for s in [item['path']]+item.get('path_aliases',[]) if (d:=normalize(s)) and (p==d or p.startswith(d+os.sep))]
    return max(items)[1] if items else 'Other/'+digest(p)[:16]
def binding(sid,b):
    p=b.get('project_name') or 'Other'
    if p=='Other':
        m=load(ROOT/f'plans/sessions/{sid}.json',{})
        key=scope(m.get('cwd'))
        return key if key.startswith('Other/') else 'Other/'+sid
    return p
# Exclude high-risk sections before indexing. Only sanitized text crosses process boundaries.
blocked=re.compile(r'(?i)project-w\s+related|afab2641-d0d3-40ee-9359-4e1b331732c9|密码|口令|明文凭据|登录凭据|凭证|私钥|(?:password|passwd|secret|token|api[_-]?key|authorization|bearer)\s*[:= ]|sk-[\w-]{10,}|S=\w+:U=|smb-user|打包机|Administrator\s+\S{5}|(?:\d{1,3}\.){3}\d{1,3}|-----BEGIN|[a-zA-Z0-9_+]{60,}|(?:ssh|svn)://|(?:https?://)[^/\s]+:[^/@\s]+@')
def clean(s):
    s=str(s or '').replace('\x00','')
    if re.search('(?i)project-w\\s+related|'+DENY,s):return ''
    return '\n'.join(line for line in s.splitlines() if not blocked.search(line)).strip()
def safe(s):return bool(s.strip()) and not blocked.search(s)
def brief(s,n=200):return ' '.join(clean(s).split())[:n]
def books():
    x=load(ROOT/'project-bindings.json')
    return {a['notebook_guid']:a['name'] for a in x['projects']+[x['fallback']]}
class Text(HTMLParser):
    def __init__(self):
        super().__init__();self.buf=[]
    def handle_starttag(self,tag,attrs):
        if tag in ('p','div','br','li','tr','h1','h2','h3'):self.buf.append('\n')
    def handle_data(self,data):self.buf.append(data)
def plain(html):
    p=Text();p.feed(html);return '\n'.join(x.strip() for x in ''.join(p.buf).splitlines() if x.strip())
class TransportError(Exception):pass
class Wire:
    def __init__(self,c):
        assert ROOT.samefile(Path.home()/'Documents/Codex/.yinxiang-auto-backup')
        expected=get(c,'accountHash')
        if not re.fullmatch('[0-9a-f]{64}',expected):raise ValueError('account not pinned')
        node=Path.home()/'.cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin/node.exe'
        self.p=subprocess.Popen([node,HERE/'remote.cjs'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,encoding='utf8',creationflags=0x08000000)
        try:
            self.account=self.call('init',accountHash=expected)['accountHash']
            if self.account!=expected:raise ValueError('account mismatch')
        except Exception:
            self.close()
            raise
    def call(self,op,book=None,**kw):
        self.p.stdin.write(json.dumps(dict(op=op,book=book,**kw))+'\n');self.p.stdin.flush()
        x=json.loads(self.p.stdout.readline())
        if 'error'in x:raise TransportError(x['error'],x.get('limit',0))
        return x['ok']
    def close(self):
        self.p.stdin.close()
        try:self.p.wait(2)
        except subprocess.TimeoutExpired:self.p.kill()
        self.p.stdout.close()
