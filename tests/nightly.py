"""Exercise source changes, scheduling and repair with synthetic data."""
from unittest.mock import patch
from guide_store import *
import guide_intake, guide_service as gs, guide_maintenance as mt, guide_cloud as gc
import guide_search as search, guide_model as gm
import guide_tool_sources as sources

root=ROOT/'project'
root.mkdir()
save(ROOT/'project-bindings.json',dict(projects=[dict(name='ProjectW',path=str(root))]))
save(DATA/'settings.json',dict(tokens=9000000,daily=500))
c=sqlite3.connect(':memory:')
c.row_factory=sqlite3.Row
init(c)
setup(c)
guide_intake.schema(c)
mt.migrate(c)
assert project('AgentTools') == Path(__file__).resolve().parents[1] / 'src'
for name in sources.FILES:
    found = parts(sources.MODULE, c, only=name)
    assert any(item['loc'].startswith(name+'#') for item in found.values()), name
print('PASS all listed AgentTools sources resolve inside src')
with c:
 c.execute('delete from guide_modules')
 put(c,'guide.schedule',pack(dict(enabled=True,calls=500,tokens=9000000,seconds=3600,workdays=False)))
 put(c,'guide.next',now()-30)
 m=dict(id='demo',project='ProjectW',name='演示',scope='测试',terms='示例',exclude='',roots=['x.lua'],enabled=True)
 c.execute('insert into guide_modules(id,project,settings) values(?,?,?)',('demo','ProjectW',pack(m)))
def fixture(a=1,b=1):
 (root/'x.lua').write_text(f'function FirstFunction()\n return {a}\nend\nfunction SecondFunction()\n return {b}\nend\n','utf8')
fixture()
# Existing articles without prior database state.
a=parts(m,c);keys=list(a)
def topic(key):return dict(key=key,title='演示'+key,terms=['示例'],goal='测试')
def sections(id):
 return [dict(key='step'+str(i),heading='小节'+str(i),body='验证例子'+id+'正文'+str(i),refs=[keys[0 if id=='bad' and i==0 else 1]]) for i in range(5)]
with c:
 for k in ['overview','bad','good']:
  saveguide(c,m,'demo.'+k,1 if k=='overview' else 2,'演示'+k,'示例','测试','摘要',sections(k),a)
 c.execute("update guides set state='published'")
 saveparts(c,'demo',a)
 c.execute('update guide_modules set signature=?',(signature(m,a),))
g=one(c,"select * from guides where id='demo.bad'")
s=json.loads(g['body'])
with patch.object(gs,'spawn',side_effect=AssertionError('daytime scan')):
 with c:put(c,'guide.next',now()+600)
 gs.launch_due(c)
assert not search.stale(c,g,s[0],{})
fixture(2)
assert search.stale(c,g,s[0],{}) and not search.stale(c,g,s[1],{})
fixture()
assert search.stale(c,g,s[0],{}),'revert bypass'
assert '待核实' in gs.api(c,dict(action='summaries',ids=['demo.bad']))['items']['demo.bad']
assert '待核实' in gs.api(c,dict(action='detail',id='demo.bad'))['body'][0]['body']
assert not gs.catalog_search(c,'验证例子bad正文0')['items']
assert gs.catalog_search(c,'验证例子bad正文1')['items']
assert not one(c,'select 1 from guide_runs')
print('stale/revert/web/CLI/no daytime worker PASS')
calls=[];mode='broken';sent=[]
def fake(payload,o,**kw):
 result=dict(summary='演示摘要',topics=[],sections=[],issues=[])
 if 'files' in payload:
  calls.append('plan');result['topics']=[topic('good'),topic('bad')]
 elif 'task' in payload:
  k=payload['task']['key'];calls.append(k)
  sec=sections(k)[0];sec['body']+='调整'
  result['sections']=[sec]
 elif 'documents' in payload:
  calls.append('audit')
  if 'demo.bad' in payload['documents'] and '修正后' not in payload['documents']['demo.bad']['sections'][0]['body']:
   result['issues']=['demo.bad / step0｜'+keys[0]+'｜结论错误，需要修正']
 elif 'targets' in payload:
  calls.append('repair')
  if mode=='broken':result['issues']=['缺少关联实现']
  else:
   k=list(payload['targets'])[0]
   result['sections']=[dict(payload['targets'][k]['section'],key=k,body='修正后内容')]
 else:raise AssertionError(list(payload))
 return result,100,'ok'
def publish(c,p,outcomes,exclude):
 with c:
  for d in c.execute("select id,state from guides").fetchall():
   if d[0] in exclude:continue
   sent.append(d[0]);outcomes[d[0]]='updated' if d[1]=='ready' else 'unchanged'
   c.execute("update guides set state='published' where id=?",(d[0],))
 return {'updated':len(outcomes)}
gm.worker.cli=fake;gc.publish=publish
def due():
 with c:put(c,'guide.next',now()-1-len(calls))
 calls.clear();sent.clear()
 gs.run(c,'due')
 row=one(c,'select * from guide_runs order by id desc limit 1')
 data=gs.api(c,dict(action='updates',id=row['id']))['items']
 runs=gs.api(c,dict(action='list'))['runs']
 assert runs[0]['id']==row['id'] and runs[0]['status']==row['phase']
 return row,data[0]
fixture(2,2)
r,d=due()
assert r['phase']=='部分成功' and 'demo.bad' not in sent and 'demo.good' in sent
assert one(c,"select version from guides where id='demo.bad'")[0]==1 and one(c,"select version from guides where id='demo.good'")[0]==2
assert mt.pending(c)['demo.bad']['count']==1
gs.api(c,dict(action='ignore',id='demo.bad',run=r['id']))
assert mt.pending(c)['demo.bad']['ignored']
r,d=due()
assert 'bad' in calls and mt.pending(c)['demo.bad']['count']==2 and not mt.pending(c)['demo.bad']['ignored']
mode='fixed'
r,d=due()
assert not mt.pending(c) and 'demo.bad' in sent
assert any(z['status']=='自动修复成功' for z in d['docs'])
assert not search.stale(c,one(c,"select * from guides where id='demo.bad'"),json.loads(one(c,"select body from guides where id='demo.bad'")[0])[0],{})
r,d=due()
assert calls==[],calls
print('nightly isolation, retries, recovery PASS')

c.close()
