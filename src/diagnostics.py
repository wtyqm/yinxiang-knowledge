"""Local observer. Business transactions never depend on a successful observation."""
from base import *
from collections import Counter
from functools import wraps
D=DATA/'diagnostics'
DB=D/'diagnostics.sqlite'
DEFAULT=dict(enabled=True,collect=True,display=True,background=True,analysis=True,panel=True,days=90,minRated=5,misses=3,gaps=3,missing=2)
def options_diag():return DEFAULT|load(D/'options.json',{})
def enabled(k='collect'):
    o=options_diag()
    return o['enabled'] and o['collect'] and o[k]
def quiet(f):
    @wraps(f)
    def guarded(*a,**kw):
        try:return f(*a,**kw)
        except Exception as exc:
            try:
                if D.exists():save(D/'last-fault.json',dict(at=now(),stage=f.__name__,error=type(exc).__name__,code=getattr(exc,'sqlite_errorname','')))
            except Exception:pass
    return guarded
def open_db(ro=False):
    if not ro:D.mkdir(parents=True,exist_ok=True)
    d=sqlite3.connect(DB.as_uri()+'?mode=ro' if ro else DB,uri=ro,timeout=.18 if 'hook' in sys.argv else 1)
    d.row_factory=sqlite3.Row
    if not ro:
        defer_hook_checkpoint(d)
        # This auxiliary WAL contains observations, never the knowledge or topic transaction.
        # Batch disk barriers at checkpoints; the main store retains its full durability.
        if sys.argv[1:]==['hook'] and d.execute('pragma journal_mode').fetchone()[0]=='wal':
            d.execute('pragma synchronous=normal')
    if ro:d.execute('pragma query_only=on')
    elif not d.execute('pragma user_version').fetchone()[0]:
        d.executescript("""
        pragma journal_mode=wal;
        begin immediate;
        create table if not exists turns(s text,t text,p text,at int,end int default 0,closed int default 0,status text,matched int default 0,loaded int default 0,words text default '',ms int default 0,receipt text default '',upto int default 0,primary key(s,t));
        create index if not exists turns_at on turns(at,p);
        create table if not exists events(seq integer primary key autoincrement,at int,p text,s text,t text,stage text,result text,detail text,k text,ms int,batch text,notify int,unique(p,s,t,stage,k));
        create index if not exists lookup on events(p,s,seq);
        create table if not exists usage_reviews(s text,t text,p text,id text,v text,level text,rating text default '未评估',reason text default '',origin text default '',primary key(s,t,id,v));
        create table if not exists changes(id text primary key,at int,p text,kind text,item text,old text,new text,refs text,batch text);
        create table if not exists report_cursor(p text,s text,seq int,primary key(p,s));
        create table if not exists daily_stats(day text,p text,item text,v text,metric text,n int,primary key(day,p,item,v,metric));
        create table if not exists snapshots(p text,item text,ver text,primary key(p,item));
        pragma user_version=1;
        commit;""")
    return d
def mask(x):
    if not safe(str(x)):return '已隐藏'
    return brief(re.sub(r'(?i)(?:[a-z]:[\\/]|https?://|\\\\)\S+|[\w.+-]+@[\w.-]+|\d{6,}|[a-z0-9_-]{28,}','…',str(x)),150)
def display(value, limit=76):
    text=str(value or '').strip()
    if not text or not safe(text) or text=='已隐藏':
        return ''
    text=re.sub(r'(?i)\b(?:[0-9a-f]{8}-[0-9a-f-]{27,}|[0-9a-f]{12,})\b|(?:map-|cloud/|Other/)[\w/-]+','…',text)
    text=re.sub(r'(?i)(?:\b(?:id|sid|tid|uuid|batch|hash|status|result|error|detail|reason)\s*[:=]\s*\S+)|(?:/[\w.-]+){2,}', '…',text)
    text=mask(text)
    if not text.strip('… .，。-') or text in ('已隐藏','未命名会话'):
        return ''
    return text[:limit].rstrip()+'…' if len(text)>limit else text

def excerpt(text):
    # Never return quoted replies, generated instruction blocks or console output.
    if private_prompt(text):return ''
    if '## My request:' in text:text=text.split('## My request:',1)[1]
    text=re.sub(r'(?s)\x60{3}.*?(?:\x60{3}|\Z)','',text)
    text=re.sub(r'\[\$[^\]]+\]\([^)]+\)','',text)
    text=re.sub(r'`([A-Za-z_][\w.]{1,60})`',r'\1',text)
    text=re.sub(r'`[^`\n]*`','',text)
    for line in text.splitlines():
        if re.match(r'^(?:    |\t)|^\s*(?:File[s]? mentioned|Image attachment|Distinguish instructions|def |class |function |local |const |import |from |return |//|--|Log\w+:|[A-Z]:[\\/])',line):continue
        line=line.strip()
        if not line or line.startswith(('>','<','[','{','#','|','---',':::','PS ','Traceback','File "')):
            continue
        if re.search(r'(?i)^\s*(?:\d{4}[-/]|(?:info|debug|error|warning)\b|\w+=|[a-z]:\\)',line):
            continue
        label=display(line,72)
        if label:
            return label if len(label)<=72 else label[:71]+'…'
    return ''


def private_prompt(text):
    return not safe(text or '') or bool(re.search(
        r'(?im)^\s*(?:# AGENTS\.md|<INSTRUCTIONS>|<environment_context>|<skill>|【知识简报)|'
        r'(?:姓名|电话|手机号|地址|账号|邮箱|身份证|密钥|验证码)\s*[:：=是]?\s*\S+|'
        r'[\w.+-]+@[\w.-]+|\d{6,}|(?:password|passwd|secret|token|api[_-]?key|authorization|bearer)\s*[:：= ]',text))

def previews_ready(d):
    return one(d,"select 1 from sqlite_master where type='table' and name='question_previews'")

@quiet
def purge_previews(d):
    if previews_ready(d):
        d.execute('delete from question_previews where expires<=?',(now(),))

@quiet
def save_preview(d,key,q):
    d.execute('''create table if not exists question_previews(
        p text,s text,t text,excerpt text not null,expires integer not null,primary key(p,s,t))''')
    purge_previews(d)
    if key[0]=='Unknown' or len(q)>3000:return
    label=excerpt(q)
    if label:
        d.execute('insert or ignore into question_previews values(?,?,?,?,?)',(*key,label,now()+1800))

@quiet
def cleanup_previews():
    if DB.exists():
        with contextlib.closing(open_db()) as d,d:purge_previews(d)

def evt(d,key,stage,res,detail='',k='',notify=0,ms=0,batch='',at=None):
    p,s,t=key
    cur=d.execute('insert or ignore into events(at,p,s,t,stage,result,detail,k,ms,batch,notify) values(?,?,?,?,?,?,?,?,?,?,?)',
        (at or now(),p,s,t,stage,res,str(detail)[:450],k or res,ms,batch,notify))
    if cur.rowcount and notify:d.execute('update turns set closed=0 where s=? and t=?',(s,t))
    return cur.rowcount
def key_of(r):return r['p'],r['s'],r['t']
def token(t):return t.replace('-','')[-10:].lower()
def strip(a,t):
    if '【知' not in a and '【完' not in a:return a
    if not re.fullmatch('[a-f0-9-]{36}',t):return a
    h=token(t)
    tail=''
    match=re.search(r'(?s)(?<=【完·'+h+r'】)(\s*\r?\n:::question_for_user\{(?:recommend=\d+)?\}\s*\r?\n### [^\r\n]+(?:(?!:::).)*\r?\n:::\s*\Z)',a)
    if match and not re.search('【(?:知识简报|完)·',match[0]):
        tail=match[0];a=a[:match.start()]
    m=re.search(r'(?ms)^[ \t]*【知识简报·'+h+r'】.*?【完·'+h+r'】\s*\Z',a)
    if m and a[:m.start()].strip() and a.count('【知识简报·'+h)==1 and a.count('【完·'+h)==1:return a[:m.start()].rstrip()+tail
    if re.search(r'【(?:知识简报|完)·'+h,a):raise ValueError('ambiguous report')
    return a
def review(d,key,i,v,level):
    p,s,t=key
    d.execute("""insert into usage_reviews(s,t,p,id,v,level) values(?,?,?,?,?,?) on conflict(s,t,id,v)
    do update set level=case when excluded.level in ('正文','来源') then excluded.level else level end""",(s,t,p,i,str(v),level))
ROUTINE=(('备份','成功'),('备份','已存在'),('索引','新增'),('模型','按规则不适用'))

def visible_receipt(value):
    # A turn already in progress at upgrade may still carry the old receipt.
    if not value.startswith('补报 '):return value
    quiet={stage+' '+result for stage,result in ROUTINE}
    parts=[x for x in value[3:].split('、') if re.sub(r' ×\d+$','',x) not in quiet]
    return '补报 '+'、'.join(parts) if parts else ''

def stages(d,key,body):
    p,s,t=key
    row=one(d,'select * from turns where p=? and s=? and t=?',*key)
    if not row:return
    from usage_report import apply
    apply(d,row,body)
    from brief_notices import acknowledge
    acknowledge(d,s,t,body)
    receipt=visible_receipt(row['receipt'])
    if row['receipt'] and (not receipt or any(re.search(re.escape(x)+r'(?=$|[。\s])',body) for x in (row['receipt'],receipt))):
        d.execute('insert into report_cursor values(?,?,?) on conflict(p,s) do update set seq=max(seq,excluded.seq)',(p,s,row['upto']))
    evt(d,key,'简报','已展示' if body else '未确认')
def consume(d,f):
    x=load(f);s,t=x['s'],x['t']
    if not all(re.fullmatch('[0-9a-f-]{36}',v) for v in (s,t)):return
    at=int(x['at']);r=one(d,'select * from turns where s=? and t=?',s,t)
    if not r:
        if x['kind'] not in ('入口','回答','隔离'):return
        p=scope(x.get('cwd','')) or 'Unknown'
        d.execute('insert or ignore into turns(s,t,p,at,status) values(?,?,?,?,?)',(s,t,p,at,'状态未知'))
        r=one(d,'select * from turns where s=? and t=?',s,t)
    key=key_of(r);kind=x['kind'];res=x['result']
    if kind=='主动查阅':
        review(d,key,x['id'],x['v'],res)
        evt(d,key,kind,res,x['cmd']+' '+x['id'],k=x['cmd']+x['id']+x['v'],at=at)
        return
    if kind=='入口':
        mark=x.get('body','')
        if re.fullmatch(r'[a-z]{2,15}(?: [0-9]{1,6})?',mark):
            evt(d,key,'入口计时','最后阶段',mark,at=at)
        d.execute('update turns set status=?,loaded=0,ms=? where s=? and t=?',(res,1350 if res=='超时' else 0,s,t))
        d.execute('delete from usage_reviews where s=? and t=? and level in ("摘要","导航")',(s,t))
    if kind=='回答':
        stages(d,key,x.get('body',''))
        d.execute('update turns set end=? where s=? and t=? and end=0',(at,s,t))
        if res!='未发现' and x.get('fingerprint'):evt(d,key,'草稿收集',res,k=x['fingerprint'],at=at)
    else:evt(d,key,kind,res,k=res+str(x.get('attempt',0)),notify=int(kind!='入口'),at=at)
@quiet
def drain(limit=100):
    if not enabled():return
    files=sorted((D/'spool').glob('*.json'))[:limit]
    if not files:return
    with contextlib.closing(open_db()) as d:
        for f in files:
            try:
                with d:consume(d,f)
                f.unlink(missing_ok=True)
            except FileNotFoundError:pass
            except (ValueError,KeyError,TypeError):
                f.replace(f.with_suffix('.invalid'))
def receipt(d,key):
    p,s,t=key
    # Filter before LIMIT so long stretches of routine events cannot bury failures.
    cursor=one(d,'select seq from report_cursor where p=? and s=?',p,s)
    start=cursor[0] if cursor else 0
    pairs=','.join('(?,?)' for _ in ROUTINE)
    items=d.execute(f"""select * from events where p=? and s=? and t!=? and notify=1
        and stage not in ('草稿收集','草稿') and seq>?
        and (stage,result) not in ({pairs})
        order by seq limit 60""",(p,s,t,start,*(v for pair in ROUTINE for v in pair))).fetchall()
    if not items:
        upto=one(d,"select max(seq) from events where p=? and s=? and t!=? and notify=1 and seq>?",p,s,t,start)[0]
        if upto:
            d.execute('insert into report_cursor values(?,?,?) on conflict(p,s) do update set seq=max(seq,excluded.seq)',(p,s,upto))
        return ''
    aliases={'accepted':'已采纳','verified':'已核验','candidate':'候选','conflict':'冲突','review':'待复核','unavailable':'不可用','stale':'已失效','拒绝 invalid':'校验未通过'}
    labels=Counter(x['stage']+' '+aliases.get(x['result'],x['result']) for x in items)
    label='补报 '+ '、'.join(k+(f' ×{n}' if n>1 else '') for k,n in labels.items())
    d.execute('update turns set receipt=?,upto=? where s=? and t=?',(label,items[-1]['seq'],s,t))
    return label
publications={}
active=None
@quiet
def step(label):
    if active is None or 'perf' not in active:return
    elapsed=round((time.perf_counter()-active['begin'])*1000)
    if active['stage']:
        active['perf'][active['stage']]+=elapsed-active['last_ms']
    active.update(stage=label,last_ms=elapsed)
    if sys.argv[1:]==['hook'] and os.getenv('YX_HOOK_START_MS'):
        print('YXSTEP',label,elapsed+active['perf']['startup'],file=sys.stderr,flush=True)

def start(p,s,t,q):
    global active
    active=None
    if not enabled():return
    stamp=os.getenv('YX_HOOK_START_MS','')
    delay=int(time.time()*1000)-int(stamp) if stamp.isdigit() else 0
    active=dict(key=(p,s,t),q=q,begin=time.perf_counter(),items={},status='',stage='',last_ms=0,perf=Counter(startup=max(0,delay)))
    step('prepare')
    drain(8)
def skip(msg):
    if active is not None:active['status']=msg
def candidate(i,v,reason,terms=(),score=0):
    if active is None:return
    prev=active['items'].get(i,('','','',0))
    active['items'][i]=(v,reason,' '.join(sorted(terms,key=lambda t:(-len(t),t))[:4]) or prev[2],score or prev[3])
def searched(words):
    if active is not None:
        active.setdefault('terms',{}).update(dict.fromkeys(words))

def lookup_trace(project,keys,aux,required,words):
    # Keep query text and free-form fragments out of durable diagnostics.
    item={'project':project,'results':[]}
    if active is None:return item
    active.setdefault('routes',[]).append(item)
    q=active['q']
    if private_prompt(q) or re.search(r'(?:[A-Za-z]:[\\/]|[/\\]\w+[/\\]|https?://)',q):return item
    sample=excerpt(q).casefold()
    def terms(values):
        return [v for v in values if len(v)<=40 and not re.search(r'\d{4}|@',v)
                and display(v)==v and (v.casefold() in sample or v=='定时任务')][:8]
    # Arbitrary text left over from segmentation is not a diagnostic label.
    labels=terms([k for k in keys if k in words or k=='定时任务'])
    item.update(core=labels,aux=terms(aux),required=terms(required))
    if len(keys)>len(labels) or len(required)>len(item['required']):
        item['note']='部分条件已隐藏'
    return item

def latest_trace():
    if active is not None and active.get('routes'):return active['routes'][-1]

def trace_item(route,g,s,why,result):
    if not route or active is None:return
    records=route['results']
    if len(records)>=12 and result not in ('已返回','来源变化，仅返回核对提示'):return
    records.append([g['id'],g['version'],s['key'],why,result])

@quiet
def save_routes(d,key,routes):
    # Optional, independent of usage accounting. Old databases upgrade lazily.
    d.execute('''create table if not exists retrieval_traces(
        p text,s text,t text,details text not null,primary key(p,s,t))''')
    d.execute('''create trigger if not exists remove_retrieval_trace after delete on turns
        begin delete from retrieval_traces where p=old.p and s=old.s and t=old.t; end''')
    d.execute('insert or ignore into retrieval_traces values(?,?,?,?)',
              (*key,json.dumps(dict(version=1,routes=routes),ensure_ascii=False,separators=(',',':'))))


def diagnostic_words(x):
    q=x['q']
    if not q or len(q)>3000 or private_prompt(q):return ''
    line=excerpt(q).casefold()
    words=[w for w in x.get('terms',{}) if w.casefold() in line and len(w)<=32 and not re.search(r'\d{4}|@',w)]
    words.sort(key=lambda w:line.find(w.casefold()))
    return mask(' '.join(words[:8])) if words else ''
@quiet
def finish(lines):
    global active
    step('finish')
    x=active;active=None
    if x is None:return
    key=x['key'];p,s,t=key;items=x['items'];h=token(t)
    hits=[i for i,y in items.items() if y[1] not in ('低相关','相对分数低')]
    sent=[i for i,y in items.items() if y[1]=='返回']
    if hits and not sent and not lines and not x['status']:
        reasons=[z[-1] for rt in x.get('routes',[]) for z in rt['results'] if z[-1]!='相关候选']
        if reasons and set(reasons)=={'同会话已返回'}:x['status']='同会话已返回'
    status=x['status'] or ('已返回' if sent or lines else '命中未加载' if hits else '无匹配')
    hidden=bool(x['q'].strip() and private_prompt(x['q']))
    words='已隐藏' if hidden else diagnostic_words(x) if not x['status'] else ''
    ms=max(1,round((time.perf_counter()-x['begin'])*1000))
    with contextlib.closing(open_db()) as d,d:
        inserted=d.execute('insert or ignore into turns(s,t,p,at,status,matched,loaded,words,ms) values(?,?,?,?,?,?,?,?,?)',(s,t,p,now(),status,len(hits),len(sent),words,ms))
        if inserted.rowcount and not hidden:
            save_preview(d,key,x['q'])
            if x.get('routes'):save_routes(d,key,x['routes'])
        if x.get('perf'):
            evt(d,key,'入口计时','毫秒',json.dumps(x['perf'],separators=(',',':')),ms=ms+x['perf']['startup'])
        evt(d,key,'自动检索',status,words,ms=ms)
        for i,(v,reason,tags,score) in items.items():
            evt(d,key,'筛选',reason,f'{i} v{v} {round(score,1)} '+(mask(tags) if tags else ''),k=i)
            if reason=='返回':review(d,key,i,v,'导航' if i.startswith(('map.','edge.','decisions.')) else '摘要')
        if not enabled('display'):return
        report=receipt(d,key)
        from brief_notices import claim
        notices=claim(d,s,t)
    from usage_report import prompt
    prompt(h,dict(status=status,matched=len(hits),loaded=len(sent)),sent,report,notices)
@quiet
def opened(p,cmd,i,v,level):
    from usage_report import active_turn,allowed
    if not DB.exists() or not enabled():return
    with contextlib.closing(open_db()) as d:
        r=active_turn(d)
        if not r or not allowed(r['p'],p,i):return
        key=key_of(r)
        try:
            with d:
                evt(d,key,'主动查阅',level,cmd+' '+i,k=cmd+i+str(v))
                if level!='目录':review(d,key,i,v,level)
        except sqlite3.OperationalError:
            if level=='目录':raise
            spool=D/'spool'
            spool.mkdir(exist_ok=True)
            save(spool/(uuid.uuid4().hex+'.json'),dict(s=r['s'],t=r['t'],at=now(),
                kind='主动查阅',result=level,cmd=cmd,id=i,v=str(v)))

last_card=None
@quiet
def waiting(s,t):
    if not DB.exists() or not enabled('background'):return
    with contextlib.closing(open_db()) as d,d:
        r=one(d,'select * from turns where s=? and t=?',s,t)
        if r:evt(d,key_of(r),'草稿','等待来源',notify=1)
@quiet
def bad(name):
    s,t=name.split('_')
    if not DB.exists() or not enabled('background'):return
    with contextlib.closing(open_db()) as d,d:
        r=one(d,'select * from turns where s=? and t=?',s,t)
        if r:evt(d,key_of(r),'草稿','校验异常',notify=1)
@quiet
def draft(src,records,total):
    if not DB.exists() or not enabled('background'):return
    key=src['project'],src['sid'],src['tid']
    with contextlib.closing(open_db()) as d,d:
        if not one(d,'select 1 from turns where p=? and s=? and t=?',*key):return
        if not total:evt(d,key,'草稿','空草稿',notify=1)
        if total>6:evt(d,key,'草稿','超过六项',str(total),notify=1)
        for ix,res,i in records:evt(d,key,'草稿',res,i,src['hash']+str(ix),1)

