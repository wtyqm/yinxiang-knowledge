"""Explicit, versioned conversation intake. Only the worker may change guides."""
from guide_store import *
import guide_tool_sources as tools
from guide_model import ask,packet

def schema(c):
    c.executescript("""
    create table if not exists intake_requests(
      id text primary key, entry text, sid text, scope text, state text, stamp integer, error text);
    create table if not exists intake_items(
      rid text, id text, m text, point text, sources text, state text, reason text, gid text,
      primary key(rid,id));
    create table if not exists intake_groups(
      rid text, gid text, revision text, state text, draft text, decision text, primary key(rid,gid));
    create table if not exists intake_results(
      rid text, item text, result text, attempts integer, cloud text, primary key(rid,item));
    create index if not exists intake_by_state on intake_groups(state);
    """)
def exists(c):
    return one(c,"select 1 from sqlite_master where type='table' and name='intake_requests'")
def enabled(c):
    return get(c,'intake.mode','on') if not (HERE/'intake.pause').exists() else 'off'
def modules(c):
    return {x['id']:x for r in c.execute('select settings from guide_modules order by id')
            if (x:=json.loads(r[0]))['enabled']}
def need(cond,msg):
    if not cond:raise ValueError(msg)
def words(s):
    return set(re.findall(r'[a-z0-9_.-]{2,}|[\u4e00-\u9fff]{2,}',s.casefold()))
def score(q,s):
    s=s.casefold()
    return sum(min(5,len(re.findall(r'(?<![a-z0-9])'+re.escape(w)+r'(?![a-z0-9])',s))
                   if w.isascii() else s.count(w)) for w in words(q))
def rows(c,sid):
    return list(c.execute("""select * from sources where sid=? and kind in ('mirror','archive')
        and guid!=? and tid not like '%/plan/%' and trim(answer)!='' order by tid,id""",(sid,DENY)))
def extract(r,prior):
    u,a,t=r['user'],r['answer'],r['title']
    if tools.generated.match(t) or not safe(t):return {}
    out={}
    # Option replies and /plan prompts frequently contain no domain nouns.
    # Let the answer supply tool context, but keep the original source filter.
    planning=bool(re.match(r'^\s*(?:>\s*[^\n]+[？?]|\[\$plan:|/plan\b)',u))
    tool_flow=bool(planning and (tools.tool.search(a) or tools.tool.search(prior)))
    tool,_=tools.classify(t,u,a,'知识库' if tool_flow else prior)
    if tool:
        tool='。'.join(l for l in tool.split('。') if not re.search(
            r'(?i)utrace|quickstart|ProjectW|CGProfile|GPU|Insights|Unreal|UE\s*\d|性能分析',l))
        if tool:out[tools.PROJECT]=clean(tool)
    # Tool design and the user's business cases must not travel together.
    if r['project']!=tools.PROJECT and not tools.tool.search(u) and not tool_flow and not (tool and u.startswith('> ')):
        a=re.sub(r'(?s)【知识简报·.*?【完·.*?】|<oai-mem-citation>.*?</oai-mem-citation>','',a)
        body=clean('\n'.join(l for l in (u+'\n'+a).splitlines()
                             if not tools.tool.search(l) and '历史参考资料' not in l))
        if body:out[r['project']]=body
    return out
def pool(c,sid):
    data={};prior=''
    for r in rows(c,sid):
        for p,s in extract(r,prior).items():
            if s:data[r['id'],p]=(r,s,digest(s,r['hash'],r['tid'],r['title']))
        prior=r['user'][:220]
    return data
def admitted(m,r):
    return m['project']==tools.PROJECT or (not any(w in r['title'].lower() for w in m['exclude'].lower().split())
            and not re.search('印象笔记知识库|知识简报·.*历史参考资料|〔主题 ',r['title']))
def preview(c,x):
    sid=x.get('sid') or os.getenv('CODEX_THREAD_ID','')
    need(isinstance(sid,str) and 0<len(sid)<=128,'请指定会话编号')
    project=x.get('project','');mid=x.get('module','')
    ms={k:m for k,m in modules(c).items() if (not mid or mid==k) and (not project or project==m['project'])}
    need(ms,'目标模块不存在、已停用或项目不匹配')
    turns=x.get('turns',[]);focus=x.get('focus',[])
    need(isinstance(turns,list) and isinstance(focus,list) and all(isinstance(s,str) and safe(s) and len(s)<=240 for s in turns+focus),'轮次或关注点无效')
    focus=list(dict.fromkeys(t.strip() for t in focus))
    raw=rows(c,sid);data=pool(c,sid)
    menu={r['tid']:brief(r['user'],68) for r in raw}
    excluded=[dict(turn=t,reason='未完成索引或无可用答案') for t in turns if t not in menu]
    batches={};items=[]
    by_source={}
    for (source,p),val in data.items():by_source.setdefault(source,[]).append((p,val))
    for r in raw:
        if turns and r['tid'] not in turns:continue
        found=False
        for p,(rr,s,h) in by_source.get(r['id'],[]):
            opts=[k for k,m in ms.items() if p==m['project'] and admitted(m,r)]
            if not opts:continue
            def weight(k):
                terms=ms[k]['terms'].split()+[ms[k]['name']]
                return sum(4*(w.lower() in s[:180].lower())+int(w.lower() in s.lower()) for w in terms if len(w)>=2)
            opts.sort(key=weight,reverse=True)
            if mid and p!=tools.PROJECT and not weight(mid) and not any(score(f,s) for f in focus):continue
            found=True
            confident=bool(mid or len(opts)==1 or weight(opts[0])>weight(opts[1]))
            batches.setdefault(p,[]).append((r,s,h,opts,confident))
        if not found:excluded.append(dict(turn=r['tid'],reason='超出所选范围或无法安全分离'))
    def add(point,p,group):
        choices=[k for k in group[0][3] if all(k in v[3] for v in group)]
        if not choices:return
        refs=[[r['id'],h,r['tid']] for r,s,h,_,_ in group]
        items.append(dict(id=digest(p,point,refs)[:16],point=point,project=p,module=choices[0],
            choices=choices,sources=refs,uncertain=not group[0][4]))
    for p,group in batches.items():
        if focus:
            for f in focus:
                if p==tools.PROJECT and (tools.business.search(f) or re.search(r'(?i)GPU|utrace|quickstart|CGProfile|Insights|Unreal',f)):continue
                if p!=tools.PROJECT and tools.tool.search(f):continue
                match=[g for g in group if score(f,g[1])]
                if not match and len(batches)==1:match=group
                if match:
                    best=max(match,key=lambda g:score(f,g[1]))
                    add(f,p,[best]+[g for g in group if g!=best and g in match])
        else:
            for idx,g in enumerate(group):
                follow=[z for z in group[idx+1:] if z[3][0]==g[3][0] and
                    re.search('更正|纠正|修正|遗漏|漏了|补充|不准确|实际是|说错|之前.*错',z[1][:500])]
                add(brief(g[1],136),p,[g]+follow)
    for f in focus:
        if not any(i['point']==f for i in items):excluded.append(dict(point=f,reason='没有可安全分配的来源'))
    scope=dict(sid=sid,turns=sorted(set(turns)),focus=focus,module=mid,project=project)
    return dict(scope=scope,turns=menu,cutoff=next(reversed(menu),''),excluded=excluded,items=items,
        modules={k:m['name'] for k,m in ms.items()},projects={k:m['project'] for k,m in ms.items()},version=digest(items,scope,ms,excluded),
        confirm=len({i['module'] for i in items})>1 or any(i['uncertain'] for i in items),
        notice='只含已索引且有答案的轮次，未索引的内容请稍后重新预览。')
def result(c,rid):
    req=one(c,'select * from intake_requests where id=?',rid)
    need(req,'找不到收录任务')
    items=[]
    for r in c.execute("""select i.*,r.result,r.attempts,r.cloud from intake_items i left join intake_results r
                 on r.rid=i.rid and r.item=i.id where i.rid=? order by i.rowid""",(rid,)):
        items.append(dict(r)|dict(sources=json.loads(r['sources']),result=json.loads(r['result'] or '[]'),
                                  cloud=json.loads(r['cloud'] or '{}')))
    groups=[]
    for g in c.execute('select * from intake_groups where rid=?',(rid,)):
        d=json.loads(g['draft'])
        groups.append({k:g[k] for k in ('gid','revision','state','decision')}|
            {k:d[k] for k in ('risk','diff','ids','basis','dependencies')})
    return dict(req)|dict(scope=json.loads(req['scope']),items=items,groups=groups)
def update(c,rid):
    states={r[0] for r in c.execute('select state from intake_items where rid=?',(rid,))}
    phase=next((x for x in ('处理中','排队中','需处理','部分发布','本地已写入','待确认') if x in states),'完成')
    c.execute('update intake_requests set state=?,stamp=? where id=?',(phase,now(),rid))
def submit(c,x,entry):
    p=preview(c,x)
    need(x.get('version')==p['version'],'预览已变化，请重新核对归属')
    chosen=x.get('selected',{i['id']:i['module'] for i in p['items']})
    need(isinstance(chosen,dict) and chosen,'请选择可处理的条目')
    rows=[]
    for i in p['items']:
        if i['id'] not in chosen:continue
        m=chosen[i['id']]
        need(m in i['choices'],'目标不在该来源的允许范围内')
        rows.append((i['id'],m,i['point'],pack(i['sources'])))
    need(len(rows)==len(chosen),'条目不在预览范围')
    need(x.get('confirmed') is True or not p['confirm'] and all(i['module']==chosen.get(i['id']) for i in p['items']),'需要一次归属确认')
    rid=digest(p['scope']['sid'],sorted(rows))[:28]
    with c:
        inserted=c.execute('insert or ignore into intake_requests values(?,?,?,?,?,?,?)',
            (rid,entry,p['scope']['sid'],pack(p['scope']|dict(cutoff=p['cutoff'],excluded=p['excluded'])),'排队中',now(),'')).rowcount
        if inserted:
            c.executemany('insert into intake_items values(?,?,?,?,?,?,?,?)',[(rid,*r,'排队中','','') for r in rows])
    return rid,inserted
def api(c,x,entry='知识中心',launch=None):
    act=x['action'];rid=x.get('id','')
    if act=='intake_preview':return preview(c,x)
    if not exists(c):
        if act=='intake_list':return dict(tasks=[])
        schema(c)
    if act=='intake_list':
        return dict(tasks=[dict(r) for r in c.execute("""select * from intake_requests where (?='' or sid=?)
            and (?=0 or exists(select 1 from intake_groups g where g.rid=intake_requests.id and g.state='待确认'))
            order by stamp desc,rowid desc limit 100 offset ?""",(x.get('sid',''),x.get('sid',''),int(bool(x.get('pending'))),max(0,int(x.get('offset',0)))))])
    if act=='intake_get':return result(c,rid)
    need(enabled(c)=='on','指定收录尚未启用或已暂停')
    if act=='intake_submit':rid,start=submit(c,x,entry)
    elif act=='intake_decide':
        gid=x.get('gid');decision=x.get('decision')
        need(decision in ('approve','reject'),'审批决定无效')
        with c:
            c.execute('begin immediate')
            g=one(c,'select * from intake_groups where rid=? and gid=?',rid,gid)
            if not g or g['revision']!=x.get('revision') or g['state']!='待确认':
                return result(c,rid)|dict(stale=not g or g['revision']!=x.get('revision') or g['decision']!=decision)
            start=decision=='approve'
            state='排队中' if start else '未采纳'
            c.execute('update intake_groups set decision=?,state=? where rid=? and gid=?',(decision,state,rid,gid))
            c.execute('update intake_items set state=?,reason=? where rid=? and gid=?',(state,'用户批准' if start else '用户拒绝',rid,gid))
            update(c,rid)
    elif act=='intake_retry':
        need(one(c,'select 1 from intake_requests where id=?',rid),'任务不存在')
        start=True
    else:raise ValueError('未知收录操作')
    if start:
        from guide_service import spawn
        (launch or spawn)('intake',rid)
    return result(c,rid)

# A separate evidence budget keeps selected turns out of the normal history lottery.
def excerpt(s,q,n):
    if len(s)<=n:return s
    lines=s.splitlines(True)
    # Keep the opening, the conclusion and matching lines with their context.
    keep={0,len(lines)-1};used=sum(len(lines[j]) for j in keep)
    for i in sorted(range(len(lines)),key=lambda j:(score(q,lines[j]),j),reverse=True):
        for j in (i,i-1,i+1):
            if 0<=j<len(lines) and j not in keep and used+len(lines[j])<n-12:
                keep.add(j);used+=len(lines[j])
    text=''.join(lines[j] for j in sorted(keep))
    return text if len(text)<=n else text[:n//2]+'…'+text[-n//2:]
def pin(r,s):
    loc=r['id']+'#指定收录'
    return 'h'+digest(loc)[:10],dict(kind='history',loc=loc,text=s,hash=digest(s),rank=r['rank'] or 0,filehash='')
def restore_pins(c,m,a):
    if not exists(c):return
    ids={r[0].split('#')[0] for r in c.execute("""select distinct p.loc from guide_parts p
       join guide_refs f on p.id=f.part join guides g on g.id=f.id and g.m=p.m
       where p.m=? and p.loc like '%#指定收录'""",(m['id'],))}
    for sid, in c.execute('select distinct sid from sources where id in (select value from json_each(?))',(pack(sorted(ids)),)) if ids else []:
        for (src,p),(r,s,h) in pool(c,sid).items():
            if p==m['project'] and src in ids and admitted(m,r):
                k,v=pin(r,s);a[k]=v
def selected(data,m,i,a):
    out={}
    refs=json.loads(i['sources'])
    for src,h,tid in sorted(refs,key=lambda r:r[2]):
        hit=data.get((src,m['project']))
        need(hit and hit[2]==h and admitted(m,hit[0]),'来源已变化或不可用，请重新预览提交')
        k,v=pin(*hit[:2]);a[k]=v
        out[k]=['history',v['loc'],excerpt(v['text'],i['point'],max(800,22000//len(refs)))]
    return out
def guide(c,k):
    return one(c,'select * from guides where id=?',k)
def base_version(c,k):
    g=guide(c,k)
    return [g['version'],digest(g['body'],g['title'],g['summary'],g['terms'],get(c,'guide.manual.'+k))] if g else [0,'']
def check_manual(c,k,body):
    cloud=one(c,'select flag,pending from guide_cloud where id=?',k)
    g=guide(c,k)
    need(not (cloud and (cloud[0] or cloud[1]) or get(c,'guide.conflict.'+k) or g and g['state']=='protected'),'人工保护或上次云端写入待核对 '+k)
    prior={s['key']:s for s in json.loads(get(c,'guide.manual.'+k,'[]'))}
    current={s['key']:s for s in body}
    need(all(current.get(key)==s for key,s in prior.items()),'人工章节受保护 '+k)
def query(c,run,m,stage,prompt,payload):
    r=ask(c,run,m['id'],'intake-'+stage,digest('intake-v2',prompt,payload),prompt,payload,manual=True)
    need(safe(pack(r)),'审查返回包含不可用内容')
    return r
def intake_evidence(m,a):
    # Retain branch conditions and launcher defaults that keyword ranking can omit.
    if m['project']=='AgentTools':
        anchors={'guide_service.py#launch_due','guide_intake.py#queued','guide_intake.py#work',
                 'guide_intake.py#components','guide_intake.py#submit','guide_intake.py#api','guide_intake.py#preview',
                 'guide_intake.py#apply_group','guide_intake.py#update','guide_intake.py#resume',
                 'guide_service.py#next_resume','guide_build.py#specs','guide_store.py#diff',
                 'guide_intake.py#stage','guide_intake.py#make_draft','guide_review.py#review_batch'}
        anchors.update(v['loc'] for v in a.values() if v['loc'].startswith('guides.js#')
                       and ('intake_' in v['text'] or '刷新进度' in v['text'] or '核对归属' in v['text']))
    elif m['project']=='ProjectW' and m['id']=='performance':
        root='Tools/QuickStart/Performance/'
        anchors={root+'Run-BattlePerf.cmd#入口',root+'Scripts/frame_waits.py#task_chain',
                 root+'Scripts/frame_waits.py#main_worker_task'}
    else:return {}
    return {k:['code',v['loc'],v['text']] for k,v in a.items() if v['kind']=='code' and v['loc'] in anchors}
def plan_point(c,run,m,a,i,pins,peers):
    docs={g['id'].split('.',1)[1]:dict(title=g['title'],summary=g['summary'],sections=[s['heading'] for s in json.loads(g['body'])])
          for g in c.execute('select * from guides where m=?',(m['id'],))}
    data=dict(request=i['rid'],point=i['point'],id=i['id'],peers=peers,scope=m['scope'],documents=docs,
              designated=pins,evidence=packet(a,list(words(i['point']))+m['terms'].split())|intake_evidence(m,a))
    r=query(c,run,m,'plan-'+i['id'],"""仅规划指定知识点。按时间顺序阅读 designated，优先后续更正。逐项考虑条件、反例、实测口径与当前实现。
先拆分可独立成立的结论与尚缺证据的断言。只要范围内仍有可用知识，按有依据部分分类并给出 topics，body 写清可采纳部分，issues 单列不得推断的内容。没有可独立成立的内容才判证据不足。项目工具适用边界、已有能力的纠正和测量反例按 scope 判断，未验证的收益、接入和版本兼容性不得推断。优先补充已有专题。仅主题相近或共享背景无需互相依赖。
sections 只返回一项，key 为输入 id，heading 只能为 补充/已有覆盖/证据不足/已被纠正/未采纳/冲突/重要变更，body 说明依据、影响或具体缺口。
refs 列出必须同时处理的 peers 编号（相互引用、同一结论或无法独立发布），无则留空。topics 列出需要修改或已覆盖的文章，已有文章必须沿用 documents 的 key，概览用 overview。新专题才给新英文 key 和完整的 title terms goal。不要为自动关联专题链接修改概览。
用户意图不代表已经实现。版本兼容性没有实测不能当作已验证。只有旧判断被后续结论取代且无须更新正文时标已被纠正。与现有结论有变且新结论有充分依据时标重要变更。范围外标未采纳。""",data)
    return validate_plan(c,m,i,pins,peers,r,docs)

def validate_plan(c,m,i,pins,peers,r,docs):
    need(len(r['sections'])==1 and r['sections'][0]['key']==i['id'],'规划遗漏指定点，需重试')
    z=r['sections'][0];status=z['heading']
    need(status in ('补充','已有覆盖','证据不足','已被纠正','未采纳','冲突','重要变更') and z['body'].strip(),'规划分类无效')
    reason=brief(z['body'],480)
    gaps=r['issues']
    if gaps and not r['topics'] and status not in ('未采纳','已被纠正'):
        status='证据不足';reason=brief(' '.join(gaps),480)
    topics={}
    for t in r['topics']:
        key=t['key']
        need(re.fullmatch('[a-zA-Z0-9_-]{1,60}',key),'专题编号无效')
        old=guide(c,m['id']+'.'+key)
        if old:t=dict(key=key,title=old['title'],terms=old['terms'].split(),goal=old['goal'])
        else:
            need(key!='overview' and t['title'].strip() and all(t['title']!=d['title'] for d in docs.values()),'概览不存在或专题同名')
        topics[key]=t
    if status not in SKIPPED:need(topics,'未指定目标文章')
    return dict(item=i,status=status,reason=reason,gaps=gaps,topics=topics,pins=pins,links=set(z['refs'])&set(peers))
SKIPPED={'证据不足','已被纠正','未采纳'}
def components(plans):
    # Resolve explicit dependencies first. A gap must not block an unrelated
    # contribution merely because both planners mentioned the same article.
    pending=dict(plans)
    ready=[]
    while pending:
        keys={next(iter(pending))}
        while True:
            more={k for k,v in pending.items() if v['links']&keys or any(k in pending[a]['links'] for a in keys)}
            if more<=keys:break
            keys.update(more)
        group=[pending.pop(k) for k in sorted(keys)]
        if any(v['status'] in SKIPPED or not v['links']<=plans.keys() for v in group):
            yield group
            continue
        # One revision per article. Otherwise the first approval invalidates
        # sibling drafts built against the same base version.
        topics={t for v in group for t in v['topics']}
        for old,other in ready[:]:
            if topics.intersection(old):
                ready.remove((old,other))
                topics.update(old)
                group.extend(other)
        ready.append((topics,group))
    for _,group in ready:yield sorted(group,key=lambda v:v['item']['id'])
class CoverageBlocked(ValueError):
    def __init__(self,issues):
        self.issues=issues
        super().__init__('覆盖复核未通过 '+brief(' '.join(issues),240))

def review_point(c,run,m,a,group,docs,pins):
    evidence={k:[a[k]['kind'],a[k]['loc'],a[k]['text'][:2200]] for x in docs for s in x[7] for k in s['refs']}
    evidence.update(intake_evidence(m,a))
    originals={x[1]:json.loads(g['body']) if (g:=guide(c,x[1])) else [] for x in docs}
    for x in docs:
        old={s['key']:s for s in originals[x[1]]}
        for s in x[7]:
            prior=old.get(s['key'],{})
            if s==prior:continue
            for k in set(s['refs']+prior.get('refs',[])):
                if k in a and a[k]['kind'] in ('code','doc'):
                    evidence[k]=[a[k]['kind'],a[k]['loc'],a[k]['text']]
    payload=dict(request=group[0]['item']['rid'],points={v['item']['id']:dict(point=v['item']['point'],sources=list(v['pins'])) for v in group},
        scope=m['scope'],limits=limits(group),designated=pins,evidence=evidence|pins,previous=originals,documents={x[1]:dict(summary=x[6],sections=x[7]) for x in docs})
    r=query(c,run,m,'coverage-'+digest(sorted(payload['points']))[:12],"""独立核对每个指定点和所有正文变化，检查是否遗漏关键数字、条件、统计口径或后续纠正，未经实测不得断言兼容。没有当前源码或实测支撑不能声称已实现。对范围外修改、错误、依据不足、遗漏、跨文档依赖未闭合列 issues，不可放行。
按 scope 和 limits 逐点检查可独立成立的部分。已明确限定或排除的缺口不算遗漏，若把缺口写成事实或仅有免责声明而没有覆盖有效结论必须阻断。历史样本和当前默认配置分开核对。
points 对应的指定问题及 designated 才是覆盖范围。limits.basis 是规划线索，不是逐句收录要求。不要将缺失的实测、无关的实现细节列为必写。只检查新增、改动及与其矛盾的原文。每条问题严格写成 文档完整编号 / 章节key｜证据编号｜具体问题及最小修正建议，必须指向一个实际存在的章节。无法安全定位则明确说明。
sections 每个 points 编号至少一条，key 为该编号，heading 仅为 普通/冲突/重要变更，refs 严格填 [文章完整编号,章节key]，body 原样摘录能直接证明覆盖的正文连续原句。既有结论的替换、反转、删除或风险不明标重要变更。summary 说明依据和影响。""",payload)
    if r['issues']:raise CoverageBlocked(r['issues'])
    out={};risk=[]
    for z in r['sections']:
        need(z['key'] in payload['points'] and z['heading'] in ('普通','冲突','重要变更') and len(z['refs'])==2,'覆盖清单格式错误')
        k,sec=z['refs'];quote=z['body'].strip()
        section=next((s for s in payload['documents'].get(k,{}).get('sections',[]) if s['key']==sec),None)
        need(section and len(quote)>=6 and quote in section['body'],'覆盖缺少可核对的原句')
        if z['heading']!='普通':risk.append(z['heading'])
        out.setdefault(z['key'],[]).append(dict(doc=k,title=next(d[3] for d in docs if d[1]==k),
            key=sec,heading=section['heading'],quote=quote,refs=[a[q]['loc'] for q in section['refs']]))
    need(out.keys()==payload['points'].keys(),'覆盖检查遗漏了指定知识点')
    return out,risk,brief(r['summary'],300)
def limits(group):
    return {v['item']['id']:dict(basis=v['reason'],gaps=v['gaps'],targets=list(v['topics'])) for v in group}

def make_draft(c,run,m,a,group,*,corrections=None):
    from guide_build import draft
    from guide_review import review_batch
    mid=m['id'];rid=group[0]['item']['rid'];ids=[v['item']['id'] for v in group]
    pins={k:s for v in group for k,s in v['pins'].items()}
    tasks={key:t for v in group for key,t in v['topics'].items()}
    scope={v['item']['id']:v['item']['point'] for v in group}
    risk=[v['status'] for v in group if v['status'] in ('冲突','重要变更')]
    docs=[];changes={};base={};diffs=[];links=[];touched={};evidence=set(pins)
    constraints=limits(group)
    for key,t in tasks.items():
        k=mid+'.'+key;old=guide(c,k);base[k]=base_version(c,k)
        previous=json.loads(old['body']) if old else []
        if all(v['status']=='已有覆盖' for v in group if key in v['topics']):
            need(old,'没有找到已覆盖的文章')
            x=(m,k,old['level'],old['title'],old['terms'],old['goal'],old['summary'],previous,a)
        else:
            # A retry must not inherit a rejected draft, even with identical source hashes.
            sig=digest(run,rid,scope,signature(m,a),base[k],pins,constraints)
            outline=('只处理 limits.targets 指向本文的指定点，保持范围外正文原样。以模块职责为准。'
                     'limits.basis 是待核对线索，只写有独立依据的部分，gaps 必须明确限定或省略。'
                     '逐点提供有直接依据的结论，相关点合并叙述，保留关键数字、条件和后续纠正。'
                     '历史样本不外推，工具能力与实测收益分开。检查已有章节与新增内容的一致性。'
                     '保留仍有效的旧引用，每个新增知识点都应有对应的指定来源。单节六条引用不够时按内容拆节。')
            x=draft(c,run,m,a,sig,t,outline,old,set(pins),
                    manual=True,correction=corrections[k] if corrections is not None else None,
                    intake=dict(points=scope,scope=m['scope'],limits=constraints,designated=pins,anchors=intake_evidence(m,a)))
        docs.append(x)
    def coverage():
        nonlocal checked
        try:checked=review_point(c,run,m,a,group,docs,pins)
        except CoverageBlocked as e:return e.issues
        return []
    checked=None
    repairs=review_batch(c,run,m,a,docs,manual=True,designated=pins,coverage=coverage,context=intake_evidence(m,a))
    mapped,flags,review=checked
    if corrections is not None:risk.append('诊断后修订')
    # Repairs can touch inherited sections. Derive every approval field from the final text.
    for x in docs:
        k=x[1];old=guide(c,k)
        need(base_version(c,k)==base[k],'复核期间基准版本变化')
        previous=json.loads(old['body']) if old else []
        before={s['key']:s for s in previous};after={s['key']:s for s in x[7]}
        evidence.update(q for s in x[7] for q in s['refs'])
        touched[k]=[name for name in after if before.get(name)!=after[name]]
        if not touched[k]:continue
        check_manual(c,k,x[7])
        if not old:
            risk.append('新专题')
            root=mid+'.overview'
            need(guide(c,root),'请先建立模块概览')
            base[root]=base_version(c,root);links.append(root)
            diffs.append(root+' 新增关联专题 → '+x[3])
        for name in touched[k]:
            s=after[name];b=before.get(name)
            need(set(s['refs'])&pins.keys(),'修订章节没有引用指定来源')
            if b and (b['heading']!=s['heading'] or b['body'] not in s['body']):risk.append('改写历史正文')
        def lines(summary,body):
            return [summary]+[v for s in body for v in [s['heading'],*s['body'].splitlines(),'依据 '+', '.join(s['refs'])]]
        diffs.append('\n'.join(difflib.unified_diff(lines(old['summary'] if old else '',previous),lines(x[6],x[7]),k+' v'+str(base[k][0]),k+' 修订',lineterm='')))
        args=list(x[2:8])
        # A body-only symbol can be outranked by an overview's topic tags.
        symbols=re.findall(r'\b[A-Za-z][A-Za-z0-9_]{2,42}\b',' '.join(scope.values()))
        modified=' '.join(after[k]['body'] for k in touched[k])
        args[2]=' '.join(dict.fromkeys(args[2].split()+[s for s in symbols if s in modified][:12]))
        changes[k]=args
    risk+=flags
    for v in group:
        i=v['item']['id']
        for row in mapped[i]:
            k=row['doc']
            need(k.split('.',1)[1] in v['topics'],'覆盖指向了无关文章')
            row['version']=base[k][0]+int(k in changes)
            row['outcome']=('已新增' if not base[k][0] or not any(s['key']==row['key'] for s in json.loads(guide(c,k)['body'])) else '已补充') if row['key'] in touched[k] else '已有覆盖'
    return dict(ids=ids,base=base,changes=changes,touched=touched,dependencies=sorted(set(links)),
        evidence={k:a[k]['hash'] for k in sorted(evidence)},config=digest(m),mapped=mapped,
        basis=[v['reason'] for v in group]+['证据缺口 '+gap for v in group for gap in v['gaps']]
              +[f'事实复核通过，自动修正 {repairs} 次',review],risk=sorted(set(risk)),diff=diffs)

def guards(c,mid,ignore=None):
    if not exists(c):return
    for row in c.execute("""select distinct g.* from intake_groups g join intake_items i
      on i.rid=g.rid and i.gid=g.gid where i.m=? and g.state in ('待确认','排队中','本地已写入','部分发布','需处理')""",(mid,)):
        if (row['rid'],row['gid'])!=ignore:yield row,json.loads(row['draft'])
def collides(c,mid,k,body,previous,ignore=None):
    before={s['key']:s for s in previous}
    changed=[s for s in body if s!=before.get(s['key'])]
    for g,d in guards(c,mid,ignore):
        if g['state'] in ('本地已写入','部分发布') and k in d['base']:return True
        if k in d['dependencies'] and not previous:return True
        if k in d['changes'] and (not previous or any(s['key'] in d['touched'][k] for s in changed)):return True
        if not changed:continue
        pins={ref.split('#')[0] for key in d['mapped'].values() for row in key for ref in row['refs'] if ref.endswith('#指定收录')}
        reserved={'h'+digest(src+'#'+title)[:10] for src,title in c.execute('select id,title from sources where id in (select value from json_each(?))',(pack(sorted(pins)),))}
        texts=[s for doc,change in d['changes'].items() for s in change[-1] if s['key'] in d['touched'][doc]]
        for s in changed:
            if reserved.intersection(s['refs']) or any(s['heading']==z['heading'] or
                   difflib.SequenceMatcher(None,s['body'][:1200],z['body'][:1200]).ratio()>.77 for z in texts):return True
    return False
def reserved_docs(c,p):
    return {k for m in modules(c).values() if m['project']==p for g,d in guards(c,m['id'])
        if g['state'] in ('本地已写入','部分发布') for k in d['base']}
def mark(c,rid,ids,state,reason):
    c.executemany('update intake_items set state=?,reason=? where rid=? and id=?',[(state,brief(reason,440),rid,i) for i in ids])
    update(c,rid)
def stage(c,rid,d):
    gid=digest(sorted(d['ids']))[:18]
    if d['changes'] and get(c,'intake.review.'+rid):
        d['risk']=sorted(set(d['risk']+['重新评估，发布前确认']))
    phase='待确认' if d['changes'] and d['risk'] else '排队中'
    with c:
        c.execute('replace into intake_groups values(?,?,?,?,?,?)',(rid,gid,digest(d),phase,pack(d),'' if phase=='待确认' else 'auto'))
        for i in d['ids']:
            c.execute('update intake_items set gid=? where rid=? and id=?',(gid,rid,i))
            c.execute('replace into intake_results values(?,?,?,0,?)',(rid,i,pack(d['mapped'][i]),'{}'))
        mark(c,rid,d['ids'],phase,' · '.join(d['risk'] or d['basis']))
    return gid,phase
def evidence(c,rid,m,items):
    a=parts(m,c);data=pool(c,one(c,'select sid from intake_requests where id=?',rid)[0])
    pins={i['id']:selected(data,m,i,a) for i in items}
    # Other conversations, including mixed-project raw history, are not sent.
    used={r[0] for r in c.execute('select distinct part from guide_refs join guides using(id) where m=?',(m['id'],))}
    used.update(k for z in pins.values() for k in z)
    a={k:v for k,v in a.items() if v['kind']!='history' or k in used}
    return a,pins
def restricted(a,pins):
    return {k:v if v['kind']!='history' or k in pins else dict(v,text='历史引用，仅保留原绑定。') for k,v in a.items()}
def apply_group(c,rid,gid,m):
    g=one(c,'select * from intake_groups where rid=? and gid=?',rid,gid)
    d=json.loads(g['draft'])
    need(g['state']=='排队中' and g['decision'] in ('approve','auto') and g['revision']==digest(d),'审批版本不符')
    items=list(c.execute('select * from intake_items where rid=? and gid=?',(rid,gid)))
    a,_=evidence(c,rid,m,items)
    c.commit()
    with c:
        c.execute('begin immediate')
        need(enabled(c)=='on','指定收录已暂停')
        if (modules(c).get(m['id'])!=m or digest(m)!=d['config'] or any(base_version(c,k)!=v for k,v in d['base'].items())
            or any(a.get(k,{}).get('hash')!=h for k,h in d['evidence'].items())):
            c.execute("update intake_groups set state='已过期' where rid=? and gid=?",(rid,gid))
            c.execute("update intake_items set state='排队中',gid='',reason='基准或依据变化，重新复核' where rid=? and gid=?",(rid,gid))
            c.executemany('delete from intake_results where rid=? and item=?',[(rid,i) for i in d['ids']])
            return False
        for k in d['dependencies']:
            check_manual(c,k,json.loads(guide(c,k)['body']))
        for k,args in d['changes'].items():
            check_manual(c,k,args[-1])
            prior=guide(c,k)
            need(not collides(c,m['id'],k,args[-1],json.loads(prior['body']) if prior else [],(rid,gid)),'有相同知识点或章节正在审批或发布')
            saveguide(c,m,k,*args,a,'指定收录 '+rid)
        if d['changes']:
            c.executemany('replace into guide_parts values(?,?,?,?,?,?)',[(m['id'],*r) for r in entries({k:a[k] for k in d['evidence']})])
        state='本地已写入' if d['changes'] else '已有覆盖'
        c.execute('update intake_groups set state=? where rid=? and gid=?',(state,rid,gid))
        mark(c,rid,d['ids'],state,' · '.join(d['basis']))
        if not d['changes']:
            for i,rs in d['mapped'].items():
                c.execute('update intake_results set cloud=? where rid=? and item=?',(pack({x['doc']:guide(c,x['doc'])['state'] for x in rs}),rid,i))
    return True
def publish_group(c,rid,gid,m):
    from guide_cloud import publish
    from guide_service import message
    g=one(c,'select * from intake_groups where rid=? and gid=?',rid,gid)
    if g['state'] not in ('本地已写入','部分发布'):return
    d=json.loads(g['draft']);outcomes={};targets=set(d['changes'])|set(d['dependencies'])
    with c:c.executemany('update intake_results set attempts=attempts+1 where rid=? and item=?',[(rid,i) for i in d['ids']])
    try:
        need(enabled(c)=='on' and modules(c).get(m['id'])==m,'收录或模块已暂停')
        for k in targets:
            need(guide(c,k)['version']==d['base'][k][0]+int(k in d['changes']),'本地版本变化，停止补发')
        publish(c,m['project'],outcomes=outcomes,targets=targets)
        need(all(outcomes.get(k) in ('created','updated','unchanged','recovered') for k in targets)
             and outcomes.get('@map') in ('created','updated','unchanged','recovered','disabled'),'发布未完成或触发人工保护')
        state='云端已确认';reason='已核对文章与云端版本'
    except Exception as e:
        c.rollback()
        if isinstance(e,TransportError) and len(e.args)>1 and e.args[1]:
            with c:put(c,'cooldown',now()+int(e.args[1])+60)
        state='部分发布' if any(x in ('created','updated','unchanged','recovered') for x in outcomes.values()) else '本地已写入'
        reason=message(e)
    with c:
        c.execute('update intake_groups set state=? where rid=? and gid=?',(state,rid,gid))
        c.executemany('update intake_results set cloud=? where rid=? and item=?',[(pack(outcomes),rid,i) for i in d['ids']])
        mark(c,rid,d['ids'],state,reason)
def resume(c,rid,gid,m):
    from guide_service import message
    try:
        state=one(c,'select state from intake_groups where rid=? and gid=?',rid,gid)[0]
        if state=='排队中' and not apply_group(c,rid,gid,m):return
        publish_group(c,rid,gid,m)
    except Exception as e:
        c.rollback()
        with c:
            c.execute("update intake_items set state='需处理',reason=? where rid=? and gid=?",(message(e),rid,gid))
            update(c,rid)
def work(c,run,rid):
    from guide_service import message
    ms=modules(c)
    for g in c.execute("""select distinct i.m,g.gid from intake_groups g join intake_items i on i.rid=g.rid and i.gid=g.gid
            where g.rid=? and g.state in ('排队中','本地已写入','部分发布')""",(rid,)).fetchall():
        need(g['m'] in ms,'目标模块已停用')
        resume(c,rid,g['gid'],ms[g['m']])
    for mid, in c.execute("""select distinct m from intake_items where rid=? and gid='' and state in ('排队中','处理中','需处理')""",(rid,)).fetchall():
        items=list(c.execute("select * from intake_items where rid=? and m=? and gid='' and state in ('排队中','处理中','需处理')",(rid,mid)))
        with c:mark(c,rid,[i['id'] for i in items],'处理中','指定证据独立复核')
        need(mid in ms,'目标模块已停用')
        m=ms[mid];a,pins=evidence(c,rid,m,items)
        c.commit()
        plans={};peers={i['id']:i['point'] for i in items}
        for i in items:
            key=i['id']
            try:
                v=plan_point(c,run,m,restricted(a,pins[key]),i,pins[key],peers)
                plans[key]=v
            except Exception as e:
                c.rollback()
                with c:mark(c,rid,[key],'需处理',message(e))
        for group in components(plans):
            keys=[v['item']['id'] for v in group]
            try:
                need(all(v['links']<=plans.keys() for v in group),'依赖项尚未成功规划')
                if any(v['status'] in SKIPPED for v in group):
                    with c:
                        for v in group:
                            state=v['status'];skip=state in SKIPPED
                            mark(c,rid,[v['item']['id']],state if skip else '证据不足',v['reason'] if skip else '关联结论无法独立成立')
                    continue
                if len(plans)>len(group):
                    a,_=evidence(c,rid,m,[v['item'] for v in group])
                    c.commit()
                d=make_draft(c,run,m,restricted(a,{k for v in group for k in v['pins']}),group)
                gid,state=stage(c,rid,d)
                if state=='排队中':resume(c,rid,gid,m)
            except Exception as e:
                c.rollback()
                with c:mark(c,rid,keys,'需处理',message(e))
def worker(c,rid):
    from guide_service import exclusive,message
    def fail(e):
        c.rollback()
        with c:c.execute("update intake_requests set state='需处理',error=?,stamp=? where id=?",(message(e),now(),rid))
    # Serialize against both scheduled runs and other approval workers.
    try:
        with exclusive():
            if enabled(c)!='on':return
            with c:
                c.execute("update intake_requests set error='',stamp=? where id=?",(now(),rid))
                run=c.execute("insert into guide_runs(start,phase,reason) values(?,'运行中',?)",(now(),'指定收录 '+rid)).lastrowid
            try:
                work(c,run,rid)
                with c:update(c,rid)
            except Exception as e:fail(e)
            finally:
                with c:c.execute("update guide_runs set end=?,phase=(select state from intake_requests where id=?) where id=?",(now(),rid,run))
    except RuntimeError as e:
        if '已有任务正在运行' not in str(e):fail(e);return
        with c:c.execute("update intake_requests set error=? where id=? and state='排队中'",('更新锁忙，请稍后继续',rid))

def queued(c):
    # No automatic retry of failed model calls, rejected items or evidence gaps.
    if enabled(c)!='on' or not exists(c):return
    r=one(c,"""select id from intake_requests r where stamp<=? and exists
        (select 1 from intake_items i where i.rid=r.id and i.state='排队中')
        order by stamp limit 1""",now()-45)
    return r[0] if r else None
