"""Versioned evidence checks. Model prose never becomes a current fact by itself."""
from topics import *
from flow import TOOL
from collections import Counter
LABEL={'verified':'已验证知识','past':'历史经验','lead':'待验证线索','expired':'已失效'}
MODE={'decision':'需要你决策','queued':'待自动验证','waiting':'等待证据','paused':'暂停引用','hold':'已暂缓','unknown':'无法判断','reject':'拒绝收录','done':'已核对'}
def setup(c):
    c.executescript("""
    create table if not exists v_feedback(id text,version text,source text,hash text,role text,quote text,primary key(id,version,source));
    create table if not exists v_items(id text primary key,p text,k text,kind text,title text,version text,mode text,grade text,why text,stamp integer);
    create table if not exists v_claims(id text,version text,card text,fingerprint text,grade text,claim text,scope text,proof text,gap text,actor text,stamp integer, primary key(id,version,card));
    create table if not exists v_changes(seq integer primary key,id text,version text,actor text,prev text,grade text,reason text,stamp integer);
    create table if not exists v_use(sid text,tid text,task text,owner text,id text,version text,action text,detail text,stamp integer,primary key(sid,tid,id));
    create table if not exists v_receipts(run text primary key,records text);
    create table if not exists v_runs(id text primary key,epoch text,p text,keys text,n int,stamp int,ended int,state text,inp int,cached int,out int);
    create table if not exists v_ai(id text,version text,fingerprint text,run text,result text,stamp int, primary key(id,version,fingerprint));
    create table if not exists v_pages(k text primary key,id text,version text,grade text,export int);
    create table if not exists v_rules(id text primary key,version text,choice text,stamp int);
    create index if not exists v_topic on v_items(k);
    """)
    put(c,'validation','1')
    c.commit()
def enabled(c):return get(c,'validation')=='1'
def name(p):return GROUPS.get(p,'其他项目')
def when(tid):
    if tid.startswith('time-'):return tid[5:15]
    if re.fullmatch('[0-9a-f]{8}-[0-9a-f]{4}-7.*',tid):
        try:return str(datetime.date.fromtimestamp(int(tid[:13].replace('-',''),16)/1000))
        except (ValueError,OverflowError,OSError):pass
    return ''
def code_file(p,file,symbol):
    if not re.fullmatch(r'[A-Za-z_]\w{3,99}',symbol):return
    root=next((Path(z['path']).resolve() for z in load(ROOT/'project-bindings.json',{}).get('projects',[]) if z['name']==p),None)
    if not root:return
    path=Path(file)
    if str(path).startswith(('\\\\','//')):return
    try:
        f=(root/path).resolve()
        if not f.is_relative_to(root) or f.suffix.lower() not in ('.h','.cpp','.lua','.cs','.hpp','.py') or not f.is_file() or f.stat().st_size>3000000:return
        text=f.read_text('utf8',errors='ignore')
        hit=re.search(r'\b'+re.escape(symbol)+r'\b',text)
        if hit:return dict(rel=f.relative_to(root).as_posix(),symbol=symbol,line=text[:hit.start()].count('\n')+1,sha=digest(text))
    except (ValueError,OSError):pass

def actor(c,id):
    row=one(c,"select action from capture_review where id=? order by stamp desc,rowid desc limit 1",id)
    return row[0] if row else ''
def inspect_item(c,x):
    k,sub,src=x['id'].split(':');t=topic(c,k);p=x['p']
    assert t['project']==p
    members={sub:None} if sub else json.loads(t['members'])
    refs=json.loads(t['refs'])
    supplement=one(c,"select * from supplements where id=? and card=? and source=? and state='pending'",k,sub,src) if sub else None
    if sub:
        if not supplement:raise ValueError('补充已变更')
        refs={src:supplement['hash']}
    def match(key,h):
        s=one(c,'select * from sources where id=? and project=? and hash=? and guid!=?',key,p,h,DENY)
        if not s or digest(p,s['title'],s['user'],s['answer'])!=h:return
        if s['kind']=='fragment' and not one(c,"""select 1 from capture_origin o join sources a on o.parent=a.id and o.hash=a.hash
                left join sources b on b.id=o.prior and b.hash=o.priorhash where o.id=? and (o.prior='' or b.id is not null)""",key):return
        return s
    valid={key:match(key,h) for key,h in refs.items()}
    missing=sum(not v for v in valid.values())
    claims=[];changed=0;seen=set()
    for key,ver in members.items():
        a=one(c,'select * from cards where id=? and project=?',key,p)
        if not a:changed+=1;continue
        if ver is not None and a['version']!=ver:changed+=1
        ev=[]
        for e in c.execute("select * from evidence where id=? and role in ('user','answer') order by source,quote",(key,)):
            s=valid.get(e['source'])
            if not s or s['hash']!=e['hash'] or not e['quote'] or e['quote'] not in s[e['role']]:continue
            ref=digest(e['role'],re.sub(r'\s+','',e['quote']))
            if ref in seen:continue
            seen.add(ref)
            ev.append(dict(src=s['id'],hash=s['hash'],role=e['role'],date=when(s['tid']),quote=e['quote']))
        loc=one(c,"select * from proof where id=?",key)
        file=code_file(p,loc['path'],loc['symbol']) if loc else None
        locator=bool(loc and file and loc['sha']==file['sha'] and a['verification']=='source' and a['state']=='verified')
        grade='lead';say=a['claim'];scope=a['scope'] or '仅原任务'
        why='缺少可核验的证据，请查对应版本、日志或测试。'
        if a['state'] in ('superseded','deleted','rejected'):
            grade='expired';why='该说法已撤回、被替代或拒绝收录。'
        elif not ev:why='原始摘录、角色或版本不能匹配，保持停引。'
        elif a['state']=='conflict':why='存在相互冲突的证据，请对照适用版本和后续记录。'
        elif locator and loc['symbol'] in a['claim'] and file['rel'] in a['claim']:
            grade='verified';say=f"{file['symbol']} 见 {file['rel']} 第 {file['line']} 行"
            scope='当前本地源码定位';why='文件指纹和符号一致，仅证明该位置存在，不证明运行时路径。'
        elif a['type']=='decision' and a['state']=='accepted' and any(e['role']=='user' and ' '.join(e['quote'].split())==a['claim'] for e in ev):
            grade='verified';why='已核对原始选择，仅说明当时决定。'
        elif a['type']=='decision':why='可回查原始要求。需区分当时选择、实际实现和验收效果。'
        elif a['type']=='idea':why='建议或推测缺少独立验证，等待源代码或实测依据。'
        elif any(e['role']=='user' for e in ev):why='原始反馈可追溯，版本、复现场景或因果关系仍需核验。'
        elif ev:why='有历史回答摘录，仍缺少独立的源码、测试或用户反馈。'
        claims.append(dict(card=key,grade=grade,claim=say,scope=scope,proof=ev,gap=why,file=file,cv=a['version'],st=a['state'],typ=a['type']))
    cl=cloud(c,k)
    guard=(cl and cl['flag']) or ('stale' if missing or changed or x['status']=='stale' else '')
    if any(r['st']=='conflict' for r in claims) or x['status'] in ('conflict','unavailable','review'):guard='conflict'
    fingerprint=digest(x['v'],refs,missing,changed,claims,guard,dict(supplement) if supplement else None)
    manual=actor(c,x['id'])
    return dict(id=x['id'],k=k,p=p,title=x['title'],kind=x['kind'],status=x['status'],version=fingerprint,claims=claims,missing=missing,changed=changed,guard=guard,manual=manual,cloud=bool(cl),count=len(seen))

def classify(z):
    if z['manual'] in ('hold','unknown','reject'):return z['manual'],'expired' if z['manual']=='reject' else 'lead','保留原有人工选择。'
    if z['guard']:
        return 'paused','lead',f"有 {z['missing']} 个来源未匹配、{z['changed']} 张卡版本变更。先核对依据和云端版本，暂停原结论。" if z['guard']=='stale' else '来源或修订冲突，需核对版本，已暂停引用。'
    a=z['claims']
    if not a:return 'waiting','lead','尚无可独立核对的结论。'
    if all(v['grade']=='expired' for v in a):return 'done','expired','依据已撤回或被取代。'
    if all(v['grade']=='verified' for v in a):return 'done','verified',a[0]['gap']
    if len(a)==1 and any(v['typ']=='decision' and re.search('今后|长期|默认规则|偏好',v['claim']) and v['proof'] and any(e['role']=='user' for e in v['proof']) for v in a):
        return 'decision','lead','需要决定今后采用的规则。确认只影响未来，不会证明过去已经实施。'
    return 'waiting','lead',next((v['gap'] for v in a if v['grade']=='lead'),a[0]['gap'])

def write_claim(c,z,v,by):
    c.execute('insert or replace into v_claims values(?,?,?,?,?,?,?,?,?,?,?)',(z['id'],z['version'],v['card'],digest(v['proof'],v.get('file')),v['grade'],v['claim'],v['scope'],pack(v['proof']),v['gap'],by,now()))
def save_item(c,z):
    old=one(c,'select * from v_items where id=?',z['id'])
    if old and old['version']==z['version']:return
    if old and old['mode']=='paused' and old['why'].startswith('新摘录') and z['status']=='stale':return
    mode,grade,why=classify(z)
    if old:
        c.execute('update v_pages set export=0 where id=?',(z['id'],))
    c.execute('replace into v_items values(?,?,?,?,?,?,?,?,?,?)',(z['id'],z['p'],z['k'],z['kind'],z['title'],z['version'],mode,grade,why,now()))
    for v in z['claims']:write_claim(c,z,v,'本地核查')
    c.execute('insert into v_changes(id,version,actor,prev,grade,reason,stamp) values(?,?,?,?,?,?,?)',(z['id'],z['version'],'本地核查',old['grade'] if old else '',grade,why,now()))
def scan(c):
    from review import pending
    found=[]
    with c:
        c.execute('begin immediate')
        for x in list(pending(c)):
            z=inspect_item(c,x);save_item(c,z);found.append(z)
        ids={x['id'] for x in found}
        for r in c.execute("select * from v_items where mode!='closed'").fetchall():
            if r['id'] not in ids:
                c.execute("update v_items set mode='closed',grade='expired',why='原待办已关闭或被替代。' where id=?",(r['id'],))
                c.execute("update v_pages set export=0 where id=?",(r['id'],))
    return found

def check_scope(c,r):
    # Supplemental projections are valid only for their reviewed evidence revision.
    if get(c,'stop:'+r['id']+':'+str(r['version'])):return 'conflict'
    if not enabled(c):return ''
    a=one(c,'select v.*,i.mode,i.version current from v_pages v left join v_items i using(id) where v.k=?',r['id'])
    if one(c,"select 1 from v_items where k=? and mode='paused' and why like '新摘录%' and kind='主题'",r['id']):return 'stale'
    if a and one(c,'select 1 from v_items i join topic_cloud cl on i.k=cl.id where i.id=? and cl.flag!=""',a['id']):return 'stale'
    if a and (a['mode'] not in ('done','waiting') or a['current']!=a['version']):return 'stale'
    return ''
def history(r):return r['label'].startswith(('历史经验','历史实测','历史分析','历史日志','历史试验'))
def mixed(r):return r['label']=='源码与历史对照'
def present(c,r,q):
    label=r['label'];text=r['summary']
    if history(r) and label!='历史经验':
        label='历史经验 · '+label
        text='仅供回顾，旧资料的适用时间和版本须回查。'+text
    if mixed(r):
        label='含历史经验'
        if intent(q):text='原记录中的当时情况，当前适用性需复查。'+text
        else:
            proof=[a['claim'] for key in json.loads(r['members']) if (a:=one(c,"select * from cards where id=? and state='verified' and verification='source'",key)) and trusted(a['claim'])]
            text='当前仅核对源码位置。'+'。'.join(proof)+'。其他内容涉及历史经验，需复测。'
    return f"[{label} · topic {r['id']}] {text}"

def may_send(c,r):
    if not enabled(c):return not history(r)
    if get(c,'verifyNoPublish')=='1':return False
    a=one(c,'select export from v_pages where k=?',r['id'])
    return not a or bool(a[0])
def intent(q):
    return bool(re.search('当时|过去|以前|历史|那时|曾经|上次|旧版',q)) and not re.search('现在|当前|还适用|是否仍|今天|如今|最新',q)
def project_now(c,r,q):
    return health(c,r)=='active' and (not history(r) or intent(q))
def compact(c,z):
    rows=c.execute('select * from v_claims where id=? and version=? order by card',(z['id'],z['version'])).fetchall()
    return [dict(claim=r['claim'],scope=r['scope'],grade=LABEL[r['grade']],gap=r['gap'],actor=r['actor']) for r in rows]
def current(c,id):
    from review import pending
    row=one(c,'select * from v_items where id=?',id)
    if not row:return
    for x in pending(c,row['p']):
        if x['id']==id:return inspect_item(c,x)
def case_action(c,d):
    if d['action'] not in ('approve','unknown','reject','hold'):raise ValueError('decision')
    with c:
        c.execute('begin immediate')
        row=one(c,'select * from v_items where id=? and p=? and version=?',d['id'],d['p'],d['v'])
        if not row or row['mode']!='decision':raise ValueError('version')
        z=current(c,d['id'])
        if not z or z['version']!=d['v'] or z['guard'] or z['manual']:raise ValueError('changed')
        a=d['action'];mode='done' if a=='approve' else a
        reason={'unknown':'无法判断，待新证据出现后再查。','hold':'人工暂缓。','reject':'拒绝收录，保留旧资料。','approve':'仅确认今后采用的规则，不代表历史事实。'}[a]
        if a=='approve':
            if len(z['claims'])!=1 or z['claims'][0]['typ']!='decision':raise ValueError()
            choice=z['claims'][0]['claim']
            c.execute('insert into v_rules values(?,?,?,?)',(z['id'],z['version'],choice,now()))
        c.execute('insert into capture_review values(?,?,?,?,?,?)',(z['id'],now(),z['p'],z['version'],a,z['title']))
        c.execute('update v_items set mode=?,why=?,stamp=? where id=?',(mode,reason,now(),d['id']))
        c.execute('insert into v_changes(id,version,actor,prev,grade,reason,stamp) values(?,?,?,?,?,?,?)',(z['id'],z['version'],'人工决策',row['grade'],row['grade'],reason,now()))
    return dict(ok=True)

