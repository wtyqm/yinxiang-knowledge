"""Batch snapshots contain stable references, never raw prompts or document copies."""
from base import *
from collections import Counter

def setup(c):
    c.execute('create table if not exists guide_updates(run integer,m text,project text,data text,primary key(run,m))')
    c.execute('create table if not exists tool_fragments(source text primary key,fingerprint text,body text,reason text)')
    c.execute('create table if not exists tool_context(sid text primary key,project text,stamp integer,mode text)')

def location(loc,kind):
    return '开发片段 '+loc.split('#')[0][:12] if kind=='history' else ('人工资料 '+digest(loc)[:12] if kind=='manual' else brief(loc,200))

def compare(old,new):
    before={s['key']:s for s in old}
    after={s['key']:s for s in new}
    changes=[]
    for key in dict.fromkeys([*before,*after]):
        a,b=before.get(key),after.get(key)
        if a==b:continue
        state='新增' if not a else '删除' if not b else '修改' if (a['heading'],a['body'])!=(b['heading'],b['body']) else '仅依据'
        changes.append(dict(key=key,name=(b or a)['heading'],state=state))
    return changes

class Batch:
    def __init__(self,c,run,m):
        self.c=c;self.run=run;self.m=m;self.slot=None;self.failed_targets=set()
        self.data=dict(mid=m['id'],module=m['name'],start=now(),sources=[],docs=[],phase='分析中',cloud='未发布')
    def save(self):
        self.c.execute('insert or replace into guide_updates values(?,?,?,?)',
            (self.run,self.m['id'],self.m['project'],json.dumps(self.data,ensure_ascii=False)))
    def checkpoint(self):
        with self.c:self.save()
    def inputs(self,a,delta):
        old={r['id']:r for r in self.c.execute('select * from guide_parts where m=?',(self.m['id'],))}
        self.old=old;self.current=a;self.delta=delta
        for k in sorted(delta):
            x,y=old.get(k),a.get(k)
            z=y or x
            self.data['sources'].append(dict(id=k,loc=location(z['loc'],z['kind']),kind=z['kind'],
                state='新增' if not x else '删除' if not y else '修改',
                before=x['hash'][:12] if x else '',after=y['hash'][:12] if y else ''))
        self.checkpoint()
    def begin(self,k,title,prev):
        refs={x for s in json.loads(prev['body']) for x in s['refs']} if prev else set()
        version=prev['version'] if prev else 0
        self.data['docs'].append(dict(id=k,title=title,before=version,after=version,
            reason='首次生成' if not prev else '引用变化' if refs & self.delta else '模块概览' if k.endswith('.overview') else '专题规划或指定复查',
            affected=sorted(refs & self.delta),review='未复核',result='未写入',changes=[],refs={}))
    def checked(self,batch,state):
        ids={x[1] for x in batch}
        for d in self.data['docs']:
            if d['id'] in ids:d['review']=state
        self.checkpoint()
    def finish(self,prior):
        for d in self.data['docs']:
            k=d['id'];old=prior.get(k)
            g=one(self.c,'select * from guides where id=?',k)
            if d.get('error'):continue
            if not g:continue
            if any(r['state']=='复核通过' and any(t.startswith(k+' / ') for t in r['targets']) for r in self.data.get('repairs',[])):
                d['fixed']=True
            d['after']=g['version']
            before=json.loads(old['body']) if old else []
            after=json.loads(g['body'])
            d['changes']=compare(before,after)
            d['refs']={s['key']:[location(self.current[r]['loc'],self.current[r]['kind']) for r in s['refs'] if r in self.current] for s in after}
            d['previousRefs']={s['key']:[location(self.old[r]['loc'],self.old[r]['kind']) for r in s['refs'] if r in self.old] for s in before}
            if g['state']=='protected':state='人工保护'
            elif not old:state='首次生成'
            elif d['before']==d['after']:state='未改变'
            elif any(x['state']!='仅依据' for x in d['changes']) or old['title']!=g['title'] or [s['key'] for s in before]!=[s['key'] for s in after]:state='正文更新'
            else:state='仅摘要或依据'
            d['result']=state
        self.data.update(phase='已检查' if self.data['docs'] else '输入无变化',end=now())
        if any(d.get('error') for d in self.data['docs']):
            self.data['phase']='部分成功' if any(not d.get('error') for d in self.data['docs']) else '失败'
        self.save()
    def fail(self,message):
        for r in self.data.get('repairs',[]):
            if r['state']=='已修正，等待复核':r['state']='复核中止'
        for d in self.data['docs']:
            d.update(result='未写入',after=d['before'],changes=[])
        self.data.update(phase='失败',error=message,end=now())
        self.checkpoint()
    def summary(self):
        docs=self.data['docs']
        n=len(self.data.get('repairs',[]))
        return ('自动修正 %d 次，'%n if n else '')+'处理 %d 篇，独立复核通过 %d 篇，新增 %d 篇，正文更新 %d 篇'%(
            len(docs),sum(d['review']=='通过' for d in docs),sum(d['result']=='首次生成' for d in docs),sum(d['result']=='正文更新' for d in docs))

def cloud_status(c,run,project,result,per_doc):
    with c:
        for m,data in c.execute('select m,data from guide_updates where run=? and project=?',(run,project)).fetchall():
            obj=json.loads(data)
            if obj['phase']=='失败':continue
            obj['cloud']=result
            if obj.get('mid'):
                from guide_maintenance import finish_cloud
                finish_cloud(c,run,project,obj,per_doc)
            else:
                for d in obj['docs']:d['cloud']=per_doc.get(d['id'],'未确认')
            c.execute('update guide_updates set data=? where run=? and m=?',(json.dumps(obj,ensure_ascii=False),run,m))

