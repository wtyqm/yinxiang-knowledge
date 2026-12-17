from guide_model import *
def specs(m,plan,old):
 root=dict(key='overview',title=('' if m['project']=='AgentTools' else m['project']+' ')+m['name'],terms=m['terms'].split(),goal=m['scope'])
 if m['id']=='interaction':
  root['terms']+='ExecuteEntry TryDoInteraction ContinueMatterInteract SendJoin OnBeginNotify OnEndNotify ActiveInteract InteractNearbyListController SendFreePlayActive ECInteractBase ECInteractManager ECAutoMoveComponent'.split()
 yield root
 yielded=set()
 for t in list(plan['topics'])+old:
  if not re.fullmatch('[a-zA-Z0-9_-]{1,60}',t['key']) or not safe(t['title']) or t['key']=='overview':continue
  if t['key'] in yielded:continue
  if any(o['title']==t['title'] and o['key']!=t['key'] for o in old):continue
  if '入座' in t['title']:t=dict(t,terms=list(t['terms']))
  if '入座' in t['title']:t['terms']+=['chair_walk_back','TryChairWalkBack','GetChairWalkBackConfig','GetChairWalkBackTarget','起身','后退']
  yielded.add(t['key'])
  yield t
def select(a,t,old,delta):
 terms=t['terms']
 focus=set()
 if old:
  for sec in json.loads(old['body']):
   if set(sec['refs'])&delta:focus.update(sec['refs'])
 words=[w.lower() for w in terms if len(w)>2]
 for k,x in a.items():
  if x['kind']=='code' and any(w in x['loc'].split('#')[-1].lower() for w in words):focus.add(k)
  if x['kind']=='code' and t['key']=='overview' and re.search('ExecuteEntry|TryDoInteraction|SendJoin|OnBeginNotify|ActiveInteract|OnEndNotify|ContinueMatterInteract|SendFreePlayActive',x['loc']):focus.add(k)
 if t['key']=='overview':
  focus={k for k in focus if re.search('ExecuteEntry|TryDoInteraction|SendJoin|OnBeginNotify|ActiveInteract|OnEndNotify|ContinueMatterInteract|SendFreePlayActive',a.get(k,{}).get('loc',''))} or focus
 if any(v['loc']=='retrieve.py#route' for v in a.values()) and (t['key']=='overview' or '检索' in t['title'] or 'matched' in terms):
  focus.update(k for k,v in a.items() if v['loc'] in ('retrieve.py#route','retrieve.py#context','guide_search.py#context'))
 p=packet(a,terms,focus,t['key']=='overview')
 for k,v in a.items():
  if v['kind']=='code' and ('入座' in t['title'] or '座椅' in t['title']) and re.search('#(?:chair_walk_back|.*(?:GetChairWalkBackConfig|TryChairWalkBack|GetChairWalkBackTarget))$',v['loc']):
   p[k]=['code',v['loc'],v['text'][:3700]]
 return p
def draft(c,run,m,a,sig,t,outline,old,delta,*,manual=False,intake=None,correction=None,trace=None):
 lv=1 if t['key']=='overview' else 2
 k=m['id']+'.'+t['key']
 previous=json.loads(old['body']) if old else []
 packet=select(a,t,old,delta)
 touched=[z['key'] for z in previous if delta.intersection(z['refs'])]
 prompt="""根据给定证据撰写可直接发布的中文技术文档。不要写资料清单或汇报，不写虚构的实测、发布日期。summary 为面向检索的100字概要，topics留空。sections按阅读顺序，每节key为唯一简短英文，heading是自然的小标题，body用纯文本，以换行分段，可用短箭头图示，不用Markdown标记，不在正文堆放证据编号。refs每节填2到6个输入evidence中真实的键，必须支持该节主要结论。当前行为只采信代码或配置，明确哪些是历史经验。不要给所有问题下相同结论。写完逐节反查证据和例外，无法支持的说法删去，严重矛盾才列入issues。修订已有文档时原样保留不受影响的章节、key、人工补充和引用，只返回新增和修改章节。修改需保留仍适用的人工内容。若确实无变化，sections返回空。"""
 if lv==1:
  prompt+="写模块全貌，7至10节，共约2600字。以业务对照开篇，入口和分支图、职责交接、生命周期、核心设计原因、异常恢复、修改入口和验证指南。"
  if m['id']=='interaction':prompt+="覆盖商人、座椅、钢琴分流，家园与自交互边界，BEGIN许可和JOIN、退出和恢复，导航终点/准备挂点/最终挂点区分，通用框架和玩法比较，避免单个需求占据全文。"
 else:prompt+="写完整专题，5至8节，共约1600字。讲清适用条件、流程、关键决策原因、失败与恢复、修改入口、验证建议。对照实际开关与代码支持能力，不能以存在函数推断开关打开。"
 if m['project']=='AgentTools':
  prompt+='仅讨论印象笔记知识库。开发会话只提取已确认的设计理由，禁止引用用户原话、项目业务细节、本机路径和内部标识符值。重要行为引用具体函数。保留已有知识，不推测未提供的实现。涉及模型限额只写“模型用量”，避免英文计量单位与敏感字段混淆。只修订依据实际变化的章节，既有专题不调整职责。'
 if not intake:
  from guide_maintenance import supplement
  # Rehydrate the changed sections, including their original historical citations.
  relevant=[z for z in previous if z['key'] in touched or get(c,'guide.recheck.'+k+'/'+z['key'])]
  prior_issue=json.loads(get(c,'guide.issue.'+k,'{}'))
  hints=[*t['terms'],prior_issue.get('reason','')]
  supplement(a,packet,relevant,hints)
  if relevant and m['project']=='AgentTools':
   prompt+='已移除的旧引用必须替换为能支持现状的有效实现。核对手动更新、按需校验与定时重试的区别，历史背景不能证明当前行为。'
 payload=dict(task=t,outline=outline,evidence=packet,previous=previous,affected=touched,removed=[x for z in previous for x in z['refs'] if x not in a])
 if not intake and m['project']=='AgentTools':
  payload['schedule']={key:val for key,val in schedule(c).items() if key in ('enabled','workdays','weekday','hour','minute')}
 if intake:
  packet.update(intake.pop('anchors',{}))
  packet.update(intake['designated'])
  payload['intake']=intake
  prompt+='本次只处理 intake.points，每条修订必须引用 intake.designated 的直接证据，并引用源码或文档佐证实现。按时间顺序保留后续更正、历史条件和统计口径。优先追加，禁止修改不相关章节。与旧说法有差异时写清新旧适用条件。不改正文则保留原摘要。'
 if correction is None:
  r=ask(c,run,m['id'],('intake-draft-' if intake else '')+t['key'],digest(sig,previous,t,packet,payload.get('schedule')),prompt,payload,manual=manual)
  if not intake and r['issues'] and trace is not None:
   from guide_maintenance import safe_reason
   from guide_updates import location
   before_packet=dict(packet)
   hints=[safe_reason(x) for x in r['issues'][:4]]
   supplement(a,packet,relevant or previous,hints,limit=94000)
   extra=[location(a[key]['loc'],a[key]['kind']) for key in packet if before_packet.get(key)!=packet[key]]
   if extra:
    record=dict(round=1,targets=[k+' / 草稿'],issues=len(hints),findings=hints,evidence=extra[:10],state='重新提炼')
    trace.data.setdefault('repairs',[]).append(record)
    trace.checkpoint()
    payload['findings']=hints
    r=ask(c,run,m['id'],'supplement-'+t['key'],digest(sig,payload),prompt,payload,manual=manual)
    record['state']='修正中止' if r['issues'] else '已修正，等待复核'
 else:
  # Local diagnosis may supply a revised proposal. No API accepts these edits.
  # Check every reference and use the same draft, review and approval gates.
  if not (manual and intake and old and safe(pack(correction))):raise ValueError('诊断修订仅适用于既有专题的指定收录')
  r=correction
  if len({s['key'] for s in r['sections']})!=len(r['sections']):raise ValueError('修订章节重复')
  for sec in r['sections']:
   if not 1<=len(sec['refs'])<=6:raise ValueError('修订引用数量无效')
   for ref in sec['refs']:
    if ref not in a or (a[ref]['kind'] not in ('doc','code') and ref not in intake['designated']):
     raise ValueError('修订来源不在当前范围')
    packet[ref]=[a[ref]['kind'],a[ref]['loc'],a[ref]['text']]
 if m['project']=='AgentTools':
  for section in [*r['sections'],r]:
   field='body' if 'body' in section else 'summary'
   section[field]=re.sub(r'(?i)\bTokens? +(?=限额|总量|用量|上限|额度|预算|消耗|统计|限制|开销|计数|数目|数量)', '模型用量', section[field])
 body={s['key']:s for s in previous}
 if r['issues']:raise ValueError('正文依据冲突 '+k+' '+brief(' '.join(r['issues']),120))
 for sec in r['sections']:
  if previous and touched and sec['key'] in body and sec['key'] not in touched:
   if not set(sec['refs']).intersection(delta):continue
  if not sec['key'] or not safe(sec['heading']+' '+sec['body']) or not sec['body'].strip():raise ValueError('章节安全检查失败 '+k)
  valid=list(dict.fromkeys(x for x in sec['refs'] if x in a and (x in packet or x in body.get(sec['key'],{}).get('refs',[]))))
  if not valid:raise ValueError('缺少出处 '+k+' '+sec['heading'])
  sec['refs']=valid
  body[sec['key']]=sec
 if previous and touched and not all(z in {s['key'] for s in r['sections']} for z in touched):
  check=next((s for s in previous if s['key'] in touched and any(x not in a for x in s['refs'])),None)
  if check:raise ValueError('依据删除，需重新生成')
 if not safe(r['summary']) or not safe(t['title']):raise ValueError('摘要安全检查失败')
 if len(body)<(5 if lv==1 else 3) or not any(a.get(x,{}).get('kind')=='code' for s in body.values() for x in s['refs']):raise ValueError('缺少章节或源码 '+k)
 if any(x not in a for z in body.values() for x in z['refs']):raise ValueError('已删除的依据待核对 '+k)
 return (m,k,lv,t['title'],' '.join(dict.fromkeys(t['terms'])),t['goal'],r['summary'],list(body.values()),a)
def build(c,run,m,*,manual=False,trace=None):
 from guide_updates import Batch
 from guide_review import review_batch,ReviewBlocked
 from guide_intake import collides,reserved_docs
 from guide_refresh import certify
 import guide_maintenance as mt
 trace=trace or Batch(c,run,m)
 mid=m['id'];a=parts(m,c);sig=signature(m,a);delta=diff(c,mid,a)
 row=one(c,'select * from guide_modules where id=?',mid)
 prior={g['id']:g for g in c.execute('select * from guides where m=?',(mid,))}
 retry=mt.pending(c,mid)
 queued={x['doc'] for x in mt.records(c,mt.QUEUE) if x['m']==mid}
 forced=queued|{k for k,i in retry.items() if i['kind']!='待发布确认'}
 forced.update(k for k in prior if get(c,'review.'+k))
 forced.discard(mid+'.@module')
 source_delta=bool(delta)
 changed=set()
 for doc,key,expected in c.execute('select r.id,r.part,r.hash from guide_refs r join guides g on g.id=r.id where g.m=?',(mid,)):
  if a.get(key,{}).get('hash')!=expected:
   delta.add(key);changed.add(doc)
 trace.inputs(a,delta)
 only=getattr(trace,'only','')
 normal=row['signature']!=sig or source_delta or mid+'.@module' in retry
 old=[dict(key=k.split('.',1)[1],title=v['title'],terms=v['terms'].split(),goal=v['goal']) for k,v in prior.items() if v['level']==2]
 p=plan(c,run,m,a,sig,old,delta,manual=manual) if normal and not only else dict(topics=[],summary=m['scope'])
 planned={x['key'] for x in p['topics']}
 p=dict(p,topics=list(p['topics'])+[x['task'] for x in retry.values() if x.get('task') and x['doc'] not in prior])
 work=[];docs={};tasks={};reviewed=set()
 reserved=reserved_docs(c,m['project'])
 def fail(k,error,kind='自动重试'):
  d=docs[k]
  if d.get('error'):return
  msg=mt.safe_reason(error)
  if '保护' in msg or '人工修改' in msg:kind='人工处理'
  if any(z in msg for z in ('额度','待核账','用量不足','次数已用完','时长上限','暂停自动重试','调用 limited')):kind='等待执行'
  d.update(error=msg,kind=kind,status=kind,review='未通过' if kind=='自动重试' else kind)
 def open_doc(k,t,prev):
  trace.begin(k,t['title'],prev)
  d=docs[k]=trace.data['docs'][-1];tasks[k]=t
  if k in retry:d.update(fromRun=retry[k]['first'],priorReason=retry[k]['reason'],reason='重试未完成文章')
  elif k in queued:d['reason']='检索待核实'
  return d
 for t in specs(m,p,old):
  k=mid+'.'+t['key'];prev=prior.get(k)
  if k in docs or (only and only!=k):continue
  if prev and k not in forced|changed and t['key'] not in planned and not (normal and t['key']=='overview'):continue
  d=open_doc(k,t,prev)
  unwritten=one(c,"select 1 from guide_cloud where id=? and coalesce(pending,'')<>''",k)
  if prev and unwritten and prev['state']!='protected':
   d.update(review='仅续传',result='未改变')
   continue
  if prev and (prev['state']=='protected' or get(c,'guide.conflict.'+k) or k in reserved):
   fail(k,'人工修改或指定收录保护');continue
  if k in retry and retry[k]['kind']=='待发布确认' and k not in changed|forced and prev:
   d.update(review='仅续传',result='未改变');continue
  if k in retry and trace.slot and retry[k].get('slot')==trace.slot and retry[k]['kind']!='等待执行':
   fail(k,retry[k]['reason'],retry[k]['kind']);d['continued']=True;continue
  try:
   task_sig=digest(sig,trace.slot or run,'retry') if k in forced else sig
   candidate=draft(c,run,m,a,task_sig,t,p['summary'],prev,delta,manual=manual,trace=trace)
   if prev and collides(c,mid,k,candidate[7],json.loads(prev['body'])):raise ValueError('指定收录保护')
   work.append(candidate)
  except (RuntimeError,ValueError) as e:fail(k,e)
 for k,x in retry.items():
  if (only and only!=k) or k in docs or k.endswith('.@module'):continue
  prev=prior.get(k)
  if x['kind']=='待发布确认' and prev:
   d=open_doc(k,dict(title=prev['title']),prev)
   d.update(review='仅续传',result='未改变')
  else:
   open_doc(k,x.get('task') or dict(title=k),prev)
   fail(k,'专题缺少有效规划，等待重新定位')
 if not prior and not planned and not docs:
  raise ValueError('专题依据不足，等待复核')
 if not prior and not any(x[2]==2 for x in work):
  for x in work:fail(x[1],'专题依据不足，等待复核')
 def audit(batch):
  if not batch:return
  try:
   review_batch(c,run,m,a,batch,trace,manual=manual)
   reviewed.update(x[1] for x in batch)
   for rec in trace.data.get('repairs',[]):
    if rec['state']=='已修正，等待复核' and all(t.split(' / ')[0] in reviewed for t in rec['targets']):rec['state']='复核通过'
  except ReviewBlocked as e:
   # Retest the surviving articles together; never infer success from an unrelated failure.
   bad={k for k in trace.failed_targets if any(x[1]==k for x in batch)}
   if not bad and len(batch)>1:
    for x in batch:audit([x])
    return
   for x in batch:
    if not bad or x[1] in bad:fail(x[1],e)
   if bad:audit([x for x in batch if x[1] not in bad])
  except (RuntimeError,ValueError) as e:
   for x in batch:fail(x[1],e)
 candidates=[x for x in work if not docs[x[1]].get('error')]
 for j in range(0,len(candidates),5):
  batch=candidates[j:j+5]
  if any(x[1] in forced|changed or x[1] not in prior or pack(x[7])!=prior[x[1]]['body'] or x[6]!=prior[x[1]]['summary'] or x[3]!=prior[x[1]]['title'] for x in batch):
   audit(batch)
  else:trace.checked(batch,'正文未变，跳过')
 with c:
  if not c.in_transaction:c.execute('begin immediate')
  if one(c,'select settings from guide_modules where id=?',mid)[0]!=row['settings']:raise RuntimeError('配置已变化')
  live=parts(m,c) if docs else a
  drift={k for k in a.keys()|live.keys() if a.get(k,{}).get('hash')!=live.get(k,{}).get('hash')}
  # Index the snapshot used for this build. Expected hashes on held articles stay unchanged.
  if only:
   keys={ref for x in candidates for sec in x[7] for ref in sec['refs']}
   c.executemany('insert or replace into guide_parts values(?,?,?,?,?,?)',[(mid,*r) for r in entries(a) if r[0] in keys])
  else:saveparts(c,mid,a)
  for item in candidates:
   k=item[1];d=docs[k];prev=prior.get(k)
   if d.get('error'):continue
   body=item[7];before=json.loads(prev['body']) if prev else []
   if any(set(s['refs'])&drift for s in body+before):
    fail(k,'处理期间引用变化，等待重新核实','等待执行');continue
   if collides(c,mid,k,body,before):
    fail(k,'指定收录保护');continue
   manual_rows=json.loads(get(c,'guide.manual.'+k,'[]'))
   if manual_rows:
    baseline={s['key']:s['body'] for s in manual_rows}
    if any(delta.intersection(s['refs']) for s in manual_rows) or any(s['key'] in baseline and s['body']!=baseline[s['key']] for s in body):
     put(c,'guide.conflict.'+k,pack(body))
     c.execute("update guides set state='protected' where id=?",(k,))
     fail(k,'人工修改保护，需核对差异');continue
   c.execute('savepoint article')
   try:
    saveguide(c,*item,reviewed=k in reviewed)
    if k in reviewed:
     g=one(c,'select * from guides where id=?',k)
     certify(c,g,body)
     for stale in set(s['key'] for s in before)-set(s['key'] for s in body):
      c.execute('delete from meta where k=?',(mt.QUEUE+k+'/'+stale,))
    put(c,'review.'+k,'')
   except (RuntimeError,ValueError) as e:
    c.execute('rollback to article')
    fail(k,e)
   finally:c.execute('release article')
  for k,d in docs.items():
   if d.get('error') and not d.get('continued'):
    issue=mt.track(c,mid,k,run,d['error'],d['kind'],task=tasks[k] if k not in prior and 'key' in tasks[k] else None,slot=trace.slot)
    d['count']=issue['count']
  if not only:mt.resolve(c,mid+'.@module',run)
  c.execute('update guide_modules set signature=?,stamp=? where id=?',(row['signature'] if only else sig,now(),mid))
  trace.finish(prior)
 return len(work)
