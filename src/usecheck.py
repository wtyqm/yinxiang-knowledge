"""Prompt-time routing stays local. Follow-up evidence is checked in background."""
from validation import *
import diagnostics as dg
def eligible(c,p,q,sid):
    from retrieve import terms
    candidates=[];tokens=set(terms(q))
    for r in c.execute("select * from v_items where p=? and mode in ('done','waiting','queued') and grade in ('past','lead')",(p,)):
        t=topic(c,r['k'])
        if not t or t['project']!=p or health(c,t) not in ('active','candidate'):continue
        if r['grade']=='past' and intent(q):continue
        page=one(c,"select t.* from v_pages v join topics t on t.id=v.k where v.id=? and v.version=?",r['id'],r['version'])
        if page and health(c,page)!='active':continue
        detail=' '.join(v[0] for v in c.execute("select claim from v_claims where id=? and version=? and grade!='expired'",(r['id'],r['version'])))
        text=(r['title']+' '+t['tags']+' '+detail).casefold()
        words={a for a in tokens if a in text and a not in ('历史','当前','现在','排查','如何','问题','开发','分析','实现','方案','知识库','知识','项目','信息','工作流','codex','验证','自动')}
        score=sum(min(10,len(w)) for w in words)
        if score<6:continue
        if page and any(w in page['summary'].casefold() for w in words):score+=4
        if actor(c,r['id']) in ('reject','hold','unknown'):continue
        if one(c,'select 1 from v_use where sid=? and id=? and version=?',sid,r['id'],r['version']):continue
        # Do not expose the proposed claim, title, evidence or raw paths here.
        subject='、'.join(sorted(words,key=lambda w:(-len(w),w))[:3])
        if not trusted(subject) or not safe(subject):continue
        candidates.append((score,r,subject))
    return max(candidates,key=lambda x:x[0],default=None)
def route(c,p,q,sid,shadow):
    if not enabled(c):return []
    hit=eligible(c,p,q,sid)
    if not hit:
        if shadow or intent(q):return []
        # Old summaries lack stable timestamped assertions. Provide a check, never their text.
        from topics import find
        for t in find(c,p,q,4):
            if not history(t) or health(c,t)!='active':continue
            from retrieve import terms
            head=(t['title']+' '+t['tags']).casefold()
            keys=[a for a in terms(q) if a in head and a not in ('现在','历史','项目','如何','当前','问题','排查','经验','知识')]
            if sum(map(len,keys))<6:continue
            task,_,tid=(dg.active or {}).get('key',(p,sid,''))
            if not tid or one(c,'select 1 from v_use where sid=? and id=? and version=?',sid,t['id'],str(t['version'])):continue
            with c:c.execute('insert or ignore into v_use values(?,?,?,?,?,?,?,?,?)',(sid,tid,task,p,t['id'],str(t['version']),'待核验','旧资料仅供回顾，需要重新核验。',now()))
            return ["[历史经验需核对 · topic "+t['id']+"] 请检查当前源码、版本和实测结果，旧记录不能证明现状。"]
        return []
    score,r,subject=hit
    if shadow:return []
    d=dg.active or {}
    task,_,tid=d.get('key',(p,sid,''))
    if not tid:return []
    rule=one(c,'select * from v_rules where id=? and version=?',r['id'],r['version'])
    if rule and not intent(q) and trusted(rule['choice']) and len(rule['choice'])<=175:
        with c:c.execute("insert or ignore into v_use values(?,?,?,?,?,?,?,?,?)",(sid,tid,task,p,r['id'],r['version'],'已引用','仅限该项目今后的规则。',now()))
        return ['[本地面板决定 · '+str(datetime.date.fromtimestamp(rule['stamp']))+'] '+rule['choice']+'。仅说明决定，不代表已实施或提供操作授权。']
    mode='历史经验需核对' if r['grade']=='past' else '仅有待验证线索'
    msg='请按本次任务范围核对“'+subject+'”的当前实现、版本或测试。未核查前请勿作为事实引用。'
    with c:
        c.execute("insert or ignore into v_use values(?,?,?,?,?,?,?,?,?)",(sid,tid,task,p,r['id'],r['version'],'待核验',mode,now()))
    dg.candidate(r['k'],topic(c,r['k'])['version'],'返回')
    return [f"[{mode} · topic {r['k']}] {msg}"]
def log_hits(c,task,sid,tid,lines):
    if not enabled(c) or not lines:return
    with c:
        for line in lines:
            for k in re.findall(r'\btopic ([a-z0-9]+)\]',line):
                t=topic(c,k)
                if not t or t['project'] not in (task,TOOL):continue
                if '需核对 ·' in line or '待验证线索 ·' in line:continue
                c.execute("insert or ignore into v_use values(?,?,?,?,?,?,?,?,?)",(sid,tid,task,t['project'],k,str(t['version']),'历史参考' if history(t) else '已命中','已提供参考，尚未确认是否采纳。',now()))
def evidence(c,s,x):
    # A returned assertion is not a proof. Only a project-local checked symbol may be added.
    if get(c,'verifyNoFeedback')=='1':return '暂停使用时回写'
    k=x.get('topic','');role=x.get('role');quote=x.get('quote','')
    if role not in ('user','answer') or not trusted(quote) or quote not in s[role] or len(quote)<6 or len(quote)>350:return '摘录未匹配'
    row=one(c,"""select u.*,i.k,i.mode from v_use u join v_items i on i.id=u.id and i.version=u.version
           where u.sid=? and u.tid=? and u.task=? and i.k=? and u.action='待核验' and u.owner=i.p""",s['sid'],s['tid'],s['project'],k)
    if not row:
        u=one(c,"select * from v_use where sid=? and tid=? and task=? and id=? and action in ('已命中','历史参考','待核验')",s['sid'],s['tid'],s['project'],k)
        t=topic(c,k) if u else None
        if not t or str(t['version'])!=u['version'] or health(c,t)!='active':return '版本或任务不匹配'
        action='已引用' if x.get('status')=='cited' and role=='answer' else '未验证'
        why='仅记录本轮使用情况，不证明技术效果。'
        if u['owner']==s['project']:
            if x.get('status')=='counterexample' and re.search('不符|不再|失败|相反|撤回|失效|已移除',quote):
                action='发现反例';why='新摘录提示冲突，待比对版本，暂时停引。'
                put(c,'stop:'+k+':'+u['version'],s['id'])
            c.execute('insert or ignore into v_feedback values(?,?,?,?,?,?)',(k,u['version'],s['id'],s['hash'],role,quote))
        c.execute('update v_use set action=?,detail=?,stamp=? where sid=? and tid=? and id=?',(action,why,now(),s['sid'],s['tid'],k))
        return action
    if not row or row['mode'] not in ('waiting','done','queued') or actor(c,row['id']) in ('reject','hold','unknown'):return '版本或任务不匹配'
    z=current(c,row['id'])
    if not z or z['version']!=row['version'] or z['guard']:return '依据变化'
    action='未验证';why='未提供独立证据，不改变原等级。'
    if row['owner']==s['project']:
        f=code_file(row['owner'],x.get('path',''),x.get('symbol','')) if x.get('path') else None
        if f and f['symbol'] in quote and f['symbol'] in str(z['claims']) and f['rel'].startswith('Azure/'):
            from retrieve import verify,validproof
            verify(c,s,f['rel'],f['symbol'],'使用时核查 · 源码定位')
            proof=one(c,"select p.* from proof p join evidence e using(id) where e.source=? and p.symbol=? and p.sha=?",s['id'],f['symbol'],f['sha'])
            if proof and validproof(proof):
                action='已验证定位';why=f['symbol']+' 位于 '+f['rel']+'，只验证符号位置。'
        elif x.get('status')=='counterexample' and re.search('不符|不再|失败|相反|撤回|失效|已移除',quote):
            action='发现反例';why='新摘录提示冲突，待比对版本，暂时停引。'
            c.execute("update v_items set mode='paused',why=? where id=?",(why,z['id']))
            c.execute("update v_pages set export=0 where id=?",(z['id'],))
        else:why='新摘录已关联，未验证效果，等待新证据。'
        c.execute('insert or ignore into v_feedback values(?,?,?,?,?,?)',(row['id'],row['version'],s['id'],s['hash'],role,quote))
    else:why='跨项目只记录核验状态，原文留在原项目。'
    c.execute("update v_use set action=?,detail=?,stamp=? where sid=? and tid=? and id=?",(action,why,now(),s['sid'],s['tid'],row['id']))
    c.execute("insert into v_changes(id,version,actor,prev,grade,reason,stamp) select id,version,'使用时验证',grade,grade,?,? from v_items where id=?",(why,now(),row['id']))
    return action
def instruction(c,sid,tid):
    if not enabled(c):return
    if one(c,"select 1 from v_use where sid=? and tid=? and action in ('待核验','已命中','历史参考')",sid,tid):
        print('仅在本轮已实际检查且允许写草稿时，可在同一草稿数组追加 type=verification、topic=本轮命中主题编号、role、quote（本轮连续原文），可选项目内 path 与 symbol 或 status=counterexample（反例）、cited（实际引用）。不得以历史线索或回复本身证明技术效果。')

