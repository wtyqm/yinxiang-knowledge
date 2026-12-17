import sqlite3,unittest
from unittest.mock import patch,Mock
import guide_intake as gi,guide_review as gr,guide_build as gb
class Tests(unittest.TestCase):
 def setUp(self):
    self.c=c=sqlite3.connect(':memory:');c.row_factory=sqlite3.Row
    c.execute('create table meta(k text primary key,v text)')
    gi.setup(c);gi.schema(c)
    self.m=dict(id='m',project='p',scope='测试',terms='abc')
    self.a={'c0000000000':dict(kind='code',loc='x#y',text='code',hash='code',rank=0),'h1111111111':dict(kind='history',loc='x#指定收录',text='history',hash='pin',rank=0)}
    self.p={'h1111111111':['history','x#指定收录','history']}
    self.s=dict(key='sec',heading='原章',body='原先的错误调度条件',refs=['c0000000000'])
    self.fix=dict(key='m.doc / sec',heading='原章',body='新的正确调度条件',refs=list(self.a))
    self.batch=[(self.m,'m.doc',2,'标题','abc','目标','摘要',[self.s],self.a)]
    self.issue='m.doc / sec｜c0000000000｜调度条件矛盾'
    self.i=dict(id='id',rid='rid',point='abc')
    self.g=[dict(status='补充',reason='经验',item=self.i,pins=self.p,topics={'doc':dict(key='doc')},gaps=['未复测'])]
    c.execute("insert into guides values('m.doc','m','p',2,'标题','abc','目标','摘要',?,1,0,'published')",(gi.pack([self.s]),))
 def test_original(self):
    with patch.object(gr,'verify',side_effect=[dict(issues=[self.issue]),dict(issues=[])]) as v,patch.object(gr,'ask',return_value=dict(issues=[],sections=[self.fix])) as a:
        self.assertEqual(gr.review_batch(self.c,1,self.m,self.a,self.batch,manual=True,designated=self.p),1)
        self.assertTrue(all(i.kwargs['designated']==self.p for i in v.call_args_list))
        self.assertIn('h1111111111',a.call_args.args[6]['evidence'])
        self.assertEqual(self.s['body'],self.fix['body'])
 def test_stop(self):
    with patch.object(gr,'verify',return_value=dict(issues=[self.issue])) as v,patch.object(gr,'ask',side_effect=[dict(issues=[],sections=[self.fix]),dict(issues=[],sections=[dict(self.fix,body='第二次修正')])]) as a:
        with self.assertRaisesRegex(gr.ReviewBlocked,'两轮'):gr.review_batch(self.c,1,self.m,self.a,self.batch,manual=True,designated=self.p)
        self.assertEqual((a.call_count,v.call_count),(2,3))
 def test_locked(self):
    gi.put(self.c,'guide.manual.m.doc',gi.pack([self.s]))
    with self.assertRaisesRegex(gr.ReviewBlocked,'保护'):gr.targets(self.c,self.batch,[self.issue])
 def test_missingpin(self):
    with patch.object(gr,'verify',return_value=dict(issues=[self.issue])),patch.object(gr,'ask',return_value=dict(issues=[],sections=[dict(self.fix,refs=['c0000000000'])])):
        with self.assertRaisesRegex(gr.ReviewBlocked,'指定来源'):gr.review_batch(self.c,1,self.m,self.a,self.batch,manual=True,designated=self.p)
 def test_scheduled(self):
    tr=Mock();tr.data={}
    with patch.object(gr,'verify',side_effect=[dict(issues=[self.issue]),dict(issues=[])]),patch.object(gr,'ask',return_value=dict(issues=[],sections=[dict(self.fix,refs=['c0000000000'])])):
        gr.review_batch(self.c,1,self.m,self.a,self.batch,tr)
        self.assertEqual(tr.data['repairs'][0]['state'],'复核通过')
 def test_partial(self):
    for heading,topics,expected in [('补充',[dict(key='doc')],'补充'),('重要变更',[dict(key='doc')],'重要变更'),('证据不足',[],'证据不足'),('未采纳',[],'未采纳'),('补充',[],'证据不足')]:
        with patch.object(gi,'query',return_value=dict(issues=['缺少硬件验证'],sections=[dict(key='id',heading=heading,body='历史观测',refs=[])],topics=topics)):
            x=gi.plan_point(self.c,1,self.m,self.a,self.i,self.p,{})
            self.assertEqual(x['status'],expected)
            self.assertEqual(x['gaps'],['缺少硬件验证'])
 def test_components(self):
    def entry(k,targets,status='补充',links=()):
        return dict(item={'id':k},status=status,topics=dict.fromkeys(targets),links=set(links))
    plans={v['item']['id']:v for v in [entry('a','x'),entry('b','x'),entry('c','y'),entry('d','xy'),
           entry('e','x','未采纳'),entry('f','z'),entry('g','x','证据不足',{'h'}),entry('h','y')]}
    groups={''.join(v['item']['id'] for v in g) for g in gi.components(plans)}
    self.assertEqual(groups,{'abcd','e','f','gh'})
 def test_coverage_gate(self):
    with patch.object(gi,'query',return_value=dict(issues=['历史样本不能外推'])):
        with self.assertRaisesRegex(ValueError,'覆盖复核未通过'):gi.review_point(self.c,1,self.m,self.a,self.g,self.batch,self.p)
 def test_shared_budget(self):
    with patch.object(gr,'verify',side_effect=[dict(issues=[self.issue]),dict(issues=[]),dict(issues=[])]) as v,patch.object(gr,'ask',side_effect=[dict(issues=[],sections=[self.fix]),dict(issues=[],sections=[dict(self.fix,body='第二次修正')])]) as a:
        coverage=Mock(side_effect=[[self.issue],[]])
        self.assertEqual(gr.review_batch(self.c,1,self.m,self.a,self.batch,manual=True,designated=self.p,coverage=coverage),2)
        self.assertEqual((a.call_count,v.call_count,coverage.call_count),(2,3,2))
 def test_stage_hold(self):
    c=self.c
    gi.put(c,'intake.review.rid','29')
    d=dict(ids=['id'],changes={'m.doc':True},risk=[],mapped={'id':[]},basis=['历史样本'])
    gid,state=gi.stage(c,'rid',d)
    self.assertEqual(state,'待确认')
    self.assertEqual(gi.one(c,'select revision from intake_groups where gid=?',gid)[0],gi.digest(d))
 def test_corrected_input(self):
    se=dict(self.fix,key='sec')
    t=dict(key='doc',title='标题',terms=['abc'],goal='目标')
    def build(section):
        r=dict(summary='修订',issues=[],sections=[section,dict(se,key='two'),dict(se,key='three')])
        return gb.draft(self.c,1,self.m,self.a,'sig',t,'',gi.guide(self.c,'m.doc'),set(self.p),manual=True,intake=dict(designated=self.p),correction=r)
    self.assertEqual(build(se)[7][0]['body'],self.fix['body'])
    with self.assertRaisesRegex(ValueError,'修订来源'):build(dict(se,refs=['h1111111111','h2222222222']))
    with self.assertRaisesRegex(ValueError,'修订章节重复'):build(dict(se,key='two'))
 def test_diagnosis_requires_approval(self):
    quote=self.fix['body']
    with patch.object(gb,'draft',return_value=self.batch[0]),patch.object(gr,'verify',side_effect=[dict(issues=[self.issue]),dict(issues=[])]),patch.object(gr,'ask',return_value=dict(issues=[],sections=[self.fix])),patch.object(gi,'query',return_value=dict(issues=[],summary='通过',sections=[dict(key='id',heading='普通',refs=['m.doc','sec'],body=quote)])):
        x=gi.make_draft(self.c,1,self.m,self.a,self.g,corrections={'m.doc':{}})
        self.assertIn('诊断后修订',x['risk'])
        self.assertEqual(gi.stage(self.c,'rid',x)[1],'待确认')
 def test_diff(self):
    quote=self.fix['body']
    with patch.object(gb,'draft',return_value=self.batch[0]) as d,patch.object(gr,'verify',side_effect=[dict(issues=[self.issue]),dict(issues=[]),dict(issues=[])]),patch.object(gr,'ask',return_value=dict(issues=[],sections=[self.fix])),patch.object(gi,'query',return_value=dict(issues=[],summary='通过',sections=[dict(key='id',heading='普通',refs=['m.doc','sec'],body=quote)])) as cov:
        x=gi.make_draft(self.c,1,self.m,self.a,self.g)
        self.assertIn(quote,x['diff'][0]);self.assertEqual(x['touched'],{'m.doc':['sec']})
        self.assertIn('改写历史正文',x['risk']);self.assertEqual(x['mapped']['id'][0]['version'],2)
        self.assertIn('未复测',str(cov.call_args.args[-1]['limits']))
        gi.make_draft(self.c,2,self.m,self.a,self.g)
        self.assertNotEqual(*[i.args[4] for i in d.call_args_list])
        self.assertNotIn(quote,gi.guide(self.c,'m.doc')['body'])
if __name__=='__main__':unittest.main(verbosity=2)
