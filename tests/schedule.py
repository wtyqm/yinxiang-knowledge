import datetime,contextlib
import base as b,guide_service as g,guide_model as model,agent,guide_store as store

stamp=lambda s:int(datetime.datetime.fromisoformat('2026-12-'+s).timestamp())
clock=stamp('16 18:00')
g.now=agent.now=lambda:clock
b.save(b.DATA/'settings.json',dict(tokens=9000000,daily=500,write=True,sync=True))
with contextlib.closing(b.connect()) as c:
 b.init(c);store.setup(c);c.execute('delete from guide_modules');c.commit()
 payload=dict(g.DEFAULT,action='schedule',workdays='1',hour=23,minute=0,calls=500,tokens=9000000)
 g.api(c,payload)
 cfg=g.schedule(c)
 assert cfg['workdays'] is True and g.api(c,dict(action='list'))['dailyTokens']==9000000
 for src,dst in [('16 22:59:59','16 23:00'),('16 23:00','17 23:00'),('17 23:00','18 23:00'),('18 23:00','21 23:00'),('19 09:00','21 23:00'),('20 23:00','21 23:00'),('21 23:00','22 23:00')]:
  assert g.next_time(cfg,stamp(src))==stamp(dst)
 print('PASS schedule API, before/exact, weekday and weekend transitions')
 for k,v in [('workdays','2'),('calls',501),('tokens',10000001)]:
  try:g.api(c,payload|{k:v})
  except ValueError:pass
  else:raise AssertionError(k)
 events=[];g.spawn=lambda *args:events.append(args)
 # An off-hour refresh requires a pending publication.
 g.launch_due(c);assert events==[]
 b.put(c,'guide.publishcheck.demo','{}');c.commit()
 clock=stamp('16 22:57')
 assert agent.next_wake(stamp('16 23:07'))==stamp('16 23:00')
 g.launch_due(c);assert events.pop()==('refresh',)
 clock=stamp('16 23:00');g.launch_due(c);assert events.pop()==('due',)
 g.run(c,'due');assert int(b.get(c,'guide.next'))==stamp('17 23:00')
 g.run(c,'due');assert c.execute('select count(*) from guide_runs').fetchone()[0]==1
 clock=stamp('19 11:00')
 assert not g.due(c) and g.planned_time(c,cfg)==stamp('21 23:00')
 g.launch_due(c);assert events.pop()==('refresh',)
 clock=stamp('21 22:59')
 assert agent.next_wake(stamp('21 23:05'))==stamp('21 23:00')
 clock=stamp('21 23:00');assert g.due(c);g.run(c,'due')
 assert int(b.get(c,'guide.next'))==stamp('22 23:00')
 print('PASS real dispatch logic with isolated DB, no modules, intercepted spawn, missed days, no duplicate, wake deadline, weekend refresh')
 g.api(c,payload|dict(enabled=False));assert not g.due(c)
 g.api(c,payload|dict(workdays='0',weeks=2))
 clock=stamp('26 23:00');assert g.due(c);g.run(c,'due')
 assert datetime.datetime.fromtimestamp(int(b.get(c,'guide.next'))).isoformat()=='2027-01-09T23:00:00'
 print('PASS pause and legacy biweekly mode')
 g.api(c,payload)
 c.executemany('insert into usage values(?,?,?,?)',[(b.day(),'guide',36000,'ok')]*94)
 c.commit()
 model.worker.cli=lambda *a,**k:({'sections':[]},40000,'ok')
 rid=c.execute("insert into guide_runs(start,phase,reason) values(?,'test','test')",(b.now(),)).lastrowid;c.commit()
 model.ask(c,rid,'test','refresh','x','',{})
 c.execute('insert into usage values(?,?,?,?)',(b.day(),'guide',9000000-94*36000-40000,'ok'));c.commit()
 try:model.ask(c,rid,'test','draft','y','',{})
 except RuntimeError as e:assert '今日剩余' in str(e)
 else:raise AssertionError()
 model.ask(c,rid,'test','draft','y','',{},manual=True)
 assert c.execute('select sum(tokens) from usage').fetchone()[0]==9040000
 print('PASS automatic call after 94 calls, daily token rejection and manual accounting with mock worker')
