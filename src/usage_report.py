"""One per-turn usage ledger for the local brief, drill-down, and summary."""
from base import DATA,sqlite3,contextlib,one,re,os,json,now
from collections import Counter
import diagnostics as dg

RATINGS=('已采纳','验收核对','辅助参考','无帮助','过时或错误','未评估')
LINE=re.compile(r'^[ \t]*(?:- )?([\w.-]{1,140})(?:#v?([a-zA-Z0-9_-]{1,32}))?\s*[｜|]\s*(?:(正文|摘要|导航|来源)\s*[｜|]\s*)?('+'|'.join(RATINGS)+r')\s*[｜|]\s*(.+?)\s*$',re.ASCII)
def counts(rows):
    ages=Counter()
    for r in rows:
        rating=r['rating']
        ages['reviews']+=1
        ages['read']+=int(r['level']=='正文')
        ages['sources']+=int(r['level']=='来源')
        ages['rated']+=int(rating!='未评估')
        ages['accepted']+=int(rating=='已采纳')
        ages['checked']+=int(rating=='验收核对')
        ages['reference']+=int(rating=='辅助参考')
        ages['eligible']+=int(rating not in ('未评估','验收核对'))
    return dict(ages)

def items(d,key):
    return d.execute('select * from usage_reviews where p=? and s=? and t=? order by id,v',key).fetchall()

def totals(rows):
    n=Counter(counts(rows))
    return f"主动展开正文 {n['read']} 篇 · 验收核对 {n['checked']} 项 · 实际采纳 {n['accepted']} 项 · 辅助参考 {n['reference']} 项"

def allowed(p,project,i):
    return p==project or (project=='AgentTools' and i.startswith('yinxiang-knowledge.'))

def active_turn(d):
    sid=os.getenv('CODEX_THREAD_ID','')
    if not sid:return
    tid=os.getenv('CODEX_TURN_ID')
    if tid:r=one(d,'select * from turns where s=? and t=?',sid,tid)
    else:r=one(d,'select * from turns where s=? order by at desc,rowid desc limit 1',sid)
    if r and not r['end'] and now()-r['at']<86400:return r

def verified_version(r,i,v):
    # Only restore a declared direct read of an actual local guide. Never trust a
    # reported number, synthesize a source, or infer reads from search results.
    with contextlib.closing(sqlite3.connect((DATA/'knowledge.sqlite').as_uri()+'?mode=ro',uri=True,timeout=.2)) as c:
        row=one(c,'''select g.project,v.v from guides g join guide_versions v on g.id=v.id
            where g.id=? and v.stamp<=? and (?='' or cast(v.v as text)=?)
            order by v.v desc limit 1''',i,r['end'] or now(),v,v)
        if row and allowed(r['p'],row[0],i):return str(row[1])

def reconcile(d,r,body,origin='Agent'):
    key=dg.key_of(r)
    seen=set();issues=[]
    for line in body.splitlines():
        m=LINE.fullmatch(line)
        if not m:continue
        i,v,level,label,reason=m.groups()
        v=v or ''
        reason=reason.strip()
        if not reason:continue
        rows=[x for x in items(d,key) if x['id']==i and (not v or x['v']==v)]
        if len(rows)>1:
            issues.append('多版本需指定版本');continue
        if rows:v=rows[0]['v']
        # Explicit body declarations can upgrade an automatically loaded summary.
        if level=='正文' and (not rows or rows[0]['level']!='正文'):
            version=verified_version(r,i,v)
            if not version:
                issues.append('正文版本无法核实');continue
            v=version
            dg.review(d,key,i,v,'正文')
            dg.evt(d,key,'主动查阅','正文','简报登记 '+i,k='topic'+i+v,at=r['end'] or now())
        elif not rows:
            issues.append('缺少可核实的查阅记录');continue
        if (i,v) in seen:continue
        seen.add((i,v))
        d.execute("""update usage_reviews set rating=?,reason=?,origin=?
            where p=? and s=? and t=? and id=? and v=? and (origin!='历史校订' or ?='历史校订')""",
            (label,dg.mask(reason),origin,*key,i,v,origin))
    return issues

def apply(d,r,body):
    key=dg.key_of(r)
    issues=reconcile(d,r,body)
    for issue in set(issues):
        dg.evt(d,key,'评价登记',issue)
    rows=items(d,key)
    actual=totals(rows)
    if '主动展开正文 ' in body and actual not in body:
        dg.evt(d,key,'简报核对','已按明细核算',actual)
    return rows

def auto_text(r):
    return (f"自动检索　匹配 {r['matched']} 项，返回 {r['loaded']} 项"
            if r['status'] in ('已返回','命中未加载','无匹配') else '自动检索　'+r['status'])

def preview(labels=''):
    # Calculate from the same parser used by Stop. A preview never assigns ratings.
    if not dg.enabled('display'):raise ValueError('简报未启用')
    dg.drain(50)
    with contextlib.closing(dg.open_db()) as d:
        d.execute('begin immediate')
        try:
            r=active_turn(d)
            if not r:raise ValueError('无活动轮次')
            key=dg.key_of(r)
            problems=reconcile(d,r,labels)
            if problems:raise ValueError('，'.join(sorted(set(problems))))
            rows=items(d,key)
            h=dg.token(r['t'])
            lines=['【知识简报·'+h+'】'+auto_text(r),totals(rows)]
            from brief_notices import pending
            lines.extend(pending(d,r['s'],r['t']))
            receipt=dg.visible_receipt(r['receipt'])
            if receipt:lines.append(receipt)
            for x in rows:
                lines.append(f"{x['id']}#{x['v']}｜{x['level']}｜{x['rating']}｜{x['reason'] or '尚未评价'}")
            return '\n'.join(lines+['【完·'+h+'】'])
        finally:d.rollback()

def prompt(h,r,sent,report,notices=()):
    ids='、'.join(sent) or '无'
    extra=''.join('\n'+line for line in [*notices,report] if line)
    print(f"""本地知识调试已启用。本轮自动返回 {ids}。若格式允许，在回答末尾输出简报，首尾标记原样保留。按本轮实际行为统计，同编号同版只记一次。查阅、复核输出和实际用于解决问题要区分。仅为验收、比对发布结果或检查正文的条目标为“验收核对”，不能据读取推断采纳。
每项单独一行，格式为 编号#版本｜层级｜评价｜一句实际影响。层级为摘要、正文、来源或导航。直接读取知识正文也要列出编号和真实版本，勿以读代码或列表代替。评价限已采纳、验收核对、辅助参考、无帮助、过时或错误、未评估。未展开正文时计 0。无条目省略评价行。勿写敏感信息、链接、推理过程。知识更新、后台检查和补报仅在本轮提供时逐行照录，不重复历史提醒。
本轮有返回或查阅时，优先在回复前用 PowerShell 的 & "$HOME/.codex/yinxiang-auto-backup/knowledge/knowledge.ps1" brief '多行评价' 核算并原样采用结果。无参数可查看当前条目和版本。按评价明细重算下方数字，正文是查阅层级，验收和采纳是互斥用途。不要直接沿用示例中的零值。此命令只预览，回答结束后按明细登记。
【知识简报·{h}】{auto_text(r)}
主动展开正文 0 篇 · 验收核对 0 项 · 实际采纳 0 项 · 辅助参考 0 项{extra}
【完·{h}】""".replace('\n\n','\n'))

