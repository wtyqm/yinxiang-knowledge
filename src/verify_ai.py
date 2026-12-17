"""Metered, evidence-only review. One attempt per item. No model tools."""
from validation import *
import worker
EPOCH='verification-20261214'
FOLLOWUP='verification-20261214-followup'
def totals(c,epoch=EPOCH):
    return dict(one(c,"select coalesce(sum(n),0) attempts,coalesce(sum(inp+out),0) tokens,count(*) batches,sum(case when state!='complete' then 1 else 0 end) blocked from v_runs where epoch=?",epoch))

def scrub(v):
    t=brief(v,460)
    t=re.sub(r'(?i)https?://\S+|[a-z]:[\\/]\S+|[\w.-]+@[\w.-]+|\b[\w-]{30,}\b|\d{8,}|\S*iphone\b(?=\s+audio)|[A-Z][a-z]+deiPhone','…',t)
    t=re.sub(r'(?i)\b(?:[a-z0-9-]+\.){2,}[a-z0-9_.-]+\b','…',t)
    if re.search(r'(?i)secret|凭据|口令|账号|明文|密码|oauth|登录|机器人标识',t) or not trusted(t):return ''
    return t
def material(c,z,extra=None):
    evidence={};refs={};dupes=set()
    def add(kind,text,ref=None):
        v=scrub(text)
        if not v or v in dupes:return
        key='E'+str(len(evidence)+1)
        evidence[key]=kind+' · '+v;dupes.add(v)
        if ref:refs[key]=ref
    for v in z['claims']:
        f=v['file']
        if f:add('本地源码只核对了符号位置',f['symbol']+' 第 '+str(f['line'])+' 行。不能证明调用路径。')
        for e in v['proof']:
            r=one(c,"select * from sources where id=? and hash=? and project=?",e['src'],e['hash'],z['p'])
            if not r:raise ValueError('source')
            meta=dict(e,card=v['card'])
            add(('用户摘录' if e['role']=='user' else '历史回答')+' '+e['date'],e['quote'],meta)
            if e['role']=='answer' and r['user'] and len(r['user'])<220:
                add('同轮用户原话 '+e['date'],r['user'],dict(meta,role='user',quote=r['user']))
            if r['kind']=='fragment':continue
            for u, in c.execute("""select user from sources where sid=? and tid>? and project=? and kind='mirror' and tid not like '%/plan/%'
                   and length(user) between 10 and 160 order by tid limit 8""",(r['sid'],r['tid'],r['project'])):
                if re.search('复测|仍然|依然|没有效果|已解决|不对|实测|修复后|改善|配置|评估',u):add('同会话后续反馈，仅用于交叉检查',u)
            if r['kind']=='archive':
                for u, in c.execute("select user from sources where sid=? and tid>? and project=? and kind='archive' and length(user) between 10 and 160 order by tid limit 4",(r['sid'],r['tid'],r['project'])):
                    if re.search('缩放|拖拽|复测|仍然|测试|有效|依然|没有效果|已解决|不对|实测|修复后|改善',u):add('同会话后续问题',u)
    for r in c.execute("""select f.quote,f.role from v_feedback f join sources s on s.id=f.source and s.hash=f.hash and s.project=?
                        where f.id=? and f.version=? order by f.rowid desc limit 3""",(z['p'],z['id'],z['version'])):
        add('使用时反馈，只作为反证线索',r['quote'])
    for line in extra or []:add('本次交叉核查，限所述材料',line)
    item=dict(source=digest(z['id'])[:12],subject=scrub(z['title']),claims=[scrub(x['claim']) for x in z['claims']],issue=classify(z)[2],evidence=evidence)
    if not safe(pack(item)) or worker.unsafe.search(pack(item)):raise ValueError('restricted')
    return item,refs

def supported(c,z,e):
    if not e or not e.get('date') or e['role']!='user' or z['guard'] or z['manual']:return ''
    s=one(c,"select * from sources where id=? and hash=? and project=?",e['src'],e['hash'],z['p'])
    if not s or digest(s['project'],s['title'],s['user'],s['answer'])!=s['hash']:return ''
    q=e['quote']
    if not q or q not in s['user'] or not trusted(q) or scrub(q)!=' '.join(q.split()) or len(q)>240:return ''
    if re.search(r'(?i)[？?]|猜测|可能|假如|建议|^\s*请|<.*>|用户名|设备名',q):return ''
    if z['p']==TOOL:
        from flow import biz
        if biz.search(q):return ''
    # Only original, attributed test statements and literal diagnostic output.
    if z['p']=='ProjectW' and any(v['card']==e['card'] and e['role']=='user' and
            any(ref['src']==e['src'] and ref['quote']==q and ref['role']=='user' for ref in v['proof']) for v in z['claims']):
        if q.startswith(('经测试，','修改完重新测试，')) and re.search('好像|仍然显示|似乎',q):
            return '用户当时的测试反馈，保留原有不确定性'
        if q=='is not valid for code signing. It may have been revoked or expired.' and 'Apple Development' in s['user']:
            return '用户当时提供的签名报错，未确定原因'
        if '日志' in s['user'] and re.fullmatch(r'id=Drag\d+ event=\d+ pointer=\d+ idx=\d+ press=(true|false) active=(true|false)->(true|false) action=move-out held=\d+->\d+',q):
            return '用户当时提供的单条移出日志'
    if re.search('实施计划|IMPLEMENT THIS PLAN|明确要求|确认采用|设计方案',s['user']) and re.search('支持|打开|采用|默认|要求|选择',q):
        return '用户当时的要求'
    if re.search('实测|测试结果|没有效果|有所改善|复测通过|已解决',q) and (q.strip()==s['user'].strip() or '实测' in q):
        return '用户当时的实测反馈'
    if re.search(r'Category\s*=|Active\s*=|日志显示',q) and '日志' in s['user']:return '用户当时提供的日志片段'
    return ''

def project(c,z,e,kind,release):
    # Only a literal, source-bound excerpt is eligible for the history section.
    v=next(a for a in z['claims'] if a['card']==e['card'])
    text=kind+'「'+' '.join(e['quote'].split())+'」'
    basis=e['date']+' · '+kind
    gap='此记录仅说明当时的情况，当前版本尚未核实。'
    historyClaim=dict(v,card='past:'+v['card'],proof=[e],grade='past',claim=text,scope=basis,gap=gap)
    write_claim(c,z,historyClaim,'AI 复核与原文核对')
    r=topic(c,z['k']);key=digest('past',z['id'],e['card'])[:12]
    old=topic(c,key)
    if old and cloud(c,key) and cloud(c,key)['flag']:raise ValueError('remote edit')
    # A separate narrow excerpt keeps the unverified parent and supplements private.
    title='【历史经验】'+r['title']
    safeTitle='【历史经验】'+kind+' · '+e['date']
    if z['kind']=='补充' or re.search('异常|已解决|失效|生效|修复|原因|优化|解决|成功|失败',title):title=safeTitle
    if '钢琴' in r['title'] and '钢琴交互' in e['quote']:title='【历史经验】钢琴交互退出后的背景音反馈'
    if 'id=Drag' in e['quote']:title='【历史经验】触摸指针移出日志 · '+e['date']
    if 'is not valid for code signing' in e['quote']:title='【历史经验】iOS 开发证书签名报错 · '+e['date']
    if 'iOS' in r['title'] and 'Category =' in text:title='【历史经验】iOS 音频会话日志 · '+e['date']
    if z['p']==TOOL:
        from flow import biz
        if biz.search(title):title=safeTitle
    tags=' '.join(re.findall(r'[A-Za-z_][A-Za-z0-9_]{4,}|[\u4e00-\u9fff]{2,8}',text))[:160] or kind
    summary=e['date']+' · '+text+'。'+gap
    body=[['历史经验',text],['范围与限制',basis+'。'+gap],['最后核查',day()]]
    store_topic(c,key,z['p'],title,tags,'历史经验',summary,body,{e['src']:e['hash']},{v['card']:v['cv']},[],'active')
    c.execute('replace into v_pages values(?,?,?,?,?)',(key,z['id'],z['version'],'past',int(release)))
def apply_check(c,z,record,refs,run,fp,release=False):
    new=current(c,z['id'])
    if not new or new['version']!=z['version'] or new['manual'] or z['manual']:raise ValueError('证据或人工操作版本变化')
    if record['verdict'] not in ('historical','partial','insufficient','contradicted'):raise ValueError('invalid')
    for field in ('finding','gap','next'):
        record[field]=scrub(record[field])[:220]
        if not record[field]:raise ValueError('unsafe finding')
    e=refs.get(record['evidence'])
    kind=supported(c,z,e) if record['verdict'] in ('historical','partial') else ''
    row=one(c,"select * from v_items where id=? and version=?",z['id'],z['version'])
    if not row or row['mode'] in ('hold','unknown','reject','closed','decision'):raise ValueError('protected')
    grade=row['grade'];mode=row['mode']
    if kind:
        project(c,z,e,kind,release);grade='past';mode='done'
    elif record['verdict']=='contradicted' or z['guard']:mode='paused'
    elif mode=='queued':mode='waiting'
    why=('仅收录有原文依据的历史部分。' if kind else '未升级。')+record['gap']+' 下一步：'+record['next']
    c.execute('insert into v_ai values(?,?,?,?,?,?)',(z['id'],z['version'],fp,run,pack(record),now()))
    c.execute('update v_items set grade=?,mode=?,why=?,stamp=? where id=?',(grade,mode,why,now(),z['id']))
    c.execute('insert into v_changes(id,version,actor,prev,grade,reason,stamp) values(?,?,?,?,?,?,?)',(z['id'],z['version'],'AI 复核',row['grade'],grade,why,now()))

def start(c,targets,extras,*,followup=False):
    gate,epoch,limit,cap=('verifyFollowup',FOLLOWUP,4,40000) if followup else ('verifyPilot',EPOCH,6,90000)
    c.execute('begin immediate')
    try:
        if get(c,'verifyNoUpgrade')=='1' or get(c,gate)!='open' or not cfg()['extract']:raise ValueError('试跑未开启')
        n=len(targets);quota=totals(c,epoch)
        if followup:
            allowed=json.loads(get(c,'verifyFollowupScope','{}'))
            if len(allowed)!=4 or get(c,'verifyPilot')!='closed' or totals(c)['blocked']:raise ValueError('scope')
            seen={key for a in c.execute("select keys from v_runs where epoch=?",(epoch,)) for key in json.loads(a[0])}
            for z in targets:
                row=one(c,'select * from v_items where id=?',z['id'])
                if not row or z['p']!='ProjectW' or z['id'] in seen or allowed.get(z['id'])!=z['version'] or row['version']!=z['version'] or row['mode']!='waiting' or z['guard'] or one(c,'select 1 from v_ai where id=?',z['id']):raise ValueError('not eligible')
        if not 1<=n<=3 or len({z['p'] for z in targets})!=1 or len({z['id'] for z in targets})!=n:raise ValueError('batch boundary')
        if quota['blocked'] or quota['attempts']+n>limit or quota['tokens']+22000>cap:raise ValueError('budget')
        jobs=[]
        for z in targets:
            live=current(c,z['id'])
            if not live or live['version']!=z['version'] or live['manual']:raise ValueError('stale')
            item,refs=material(c,z,extras.get(z['id']))
            fp=digest(item,z['version'])
            if one(c,'select 1 from v_ai where id=? and version=? and fingerprint=?',z['id'],z['version'],fp):raise ValueError('duplicate')
            jobs.append((z,item,refs,fp))
        run=uuid.uuid4().hex
        c.execute("insert into v_runs values(?,?,?,?,?,?,null,'reserved',null,null,null)",(run,epoch,targets[0]['p'],pack({z['id']:z['version'] for z in targets}),n,now()))
        c.commit();return run,jobs
    except Exception:c.rollback();raise
def execute(c,targets,extras,*,followup=False):
    gate='verifyFollowup' if followup else 'verifyPilot'
    run,jobs=start(c,targets,extras,followup=followup)
    worker.meter=worker.cached=None
    state='unknown';total=0
    try:
        result,total,status=worker.cli([j[1] for j in jobs],cfg(),verification=True)
        if not worker.meter or total!=sum(worker.meter) or total<=0:raise ValueError('meter')
        state='hold'
        if status!='ok' or set(result)!=set(j[1]['source'] for j in jobs):raise ValueError(status)
        with c:
            clean_records={k:{a:scrub(v) for a,v in r.items()} for k,r in result.items()}
            c.execute('insert into v_receipts values(?,?)',(run,pack(clean_records)))
            c.execute("update v_runs set state='hold',ended=?,inp=?,cached=?,out=? where id=?",(now(),worker.meter[0],worker.cached,worker.meter[1],run))
        with c:
            c.execute('begin immediate')
            if get(c,'verifyNoUpgrade')=='1' or get(c,gate)!='open':raise ValueError('paused')
            for z,item,refs,fp in jobs:
                rec=result[item['source']]
                if rec['evidence'] and rec['evidence'] not in item['evidence']:raise ValueError('unsupported evidence')
                apply_check(c,z,rec,refs,run,fp)
            c.execute("update v_runs set state='complete',ended=?,inp=?,cached=?,out=? where id=?",(now(),worker.meter[0],worker.cached,worker.meter[1],run))
        return total
    except Exception:
        with c:
            i,o=worker.meter or (None,None)
            c.execute('update v_runs set state=?,ended=?,inp=?,cached=?,out=? where id=?',(state,now(),i,worker.cached,o,run))
            put(c,gate,'closed')
        raise

