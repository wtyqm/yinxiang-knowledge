"""Verified UI navigation independent of article prose. Never execute a task."""
from base import HERE,digest,one,hashlib,re
import diagnostics as dg

def navigation(session,c,body,trace,limit):
    if not one(c,"select 1 from guide_modules where id='yinxiang-knowledge' and project='AgentTools' and json_extract(settings,'$.enabled')=1"):return ''
    try:
        js=(HERE/'guides.js').read_text('utf-8-sig')
        py=(HERE/'guide_intake.py').read_text('utf-8-sig')
    except (OSError,UnicodeError):return ''
    # Fail closed when either the controls or their backing rules change.
    expected=('700d50d0d1f1a4c9b3bde9da518e702662efe441a92db7fcfe91bc1c9b380120', '388fdf676eea3e33d5e0ebd452b4b2229415a0b20af68c36bfc09f393556f0d8')
    if tuple(hashlib.sha256(v.encode()).hexdigest() for v in (js[js.find("const pane=html=>"):],py))!=expected:return ''
    if (HERE/'intake.pause').exists() or one(c,"select 1 from meta where k='intake.mode' and v!='on'"):return ''
    if re.search('待处理|排队|进度|任务|确认|失败|审批|重试|没.*变化|没有变化|没动静|一直|状态',body):
        key='status'
        msg='打开「收录任务」，选择对应任务并点「刷新进度」，核对每项状态和原因。排队中或处理中先等待。待确认时查看关联差异，再决定是否批准本组。需处理时先检查失败原因，修正后点「继续未完成项」。复核失败不能视为已发布。'
    else:
        key='select'
        msg='在「指定收录」中按会话编号载入会话。收录整段时全选已索引轮次，指定知识点留空，点「核对归属」，确认分组后点「确认归属并送审」。在「收录任务」查看进度。'
    if len(msg)+65>=limit:return ''
    name='map.intake.'+key
    fp=digest(msg)
    seen=one(c,"select 1 from guide_seen where sid=? and id=? and section=? and state=?",session.s,name,key,fp)
    if trace is not None:trace['navigation']='已返回过' if seen else '当前收录控件'
    if seen:return ''
    session.receipts.append(['AgentTools',name,key,fp,'nav',1,None])
    dg.candidate(name,1,'返回')
    return '[AgentTools][导航 '+name+'] '+msg
