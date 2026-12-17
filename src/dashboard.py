"""On-demand loopback dashboard. Reads are isolated from version-bound review submissions."""
import sys,os
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from diagnostics import *
import usage_report as usage
import observer as ob
import http.server,urllib.parse,msvcrt,secrets,webbrowser,threading,collections
from collections import defaultdict
PORTFILE=D/'viewer.json'
STOPFILE=D/'viewer.stop'
def readkb():
    c=sqlite3.connect((DATA/'knowledge.sqlite').as_uri()+'?mode=ro',uri=True,timeout=.4)
    c.row_factory=sqlite3.Row
    c.execute('pragma query_only=on')
    return c
def rows(d,sql,*args):return [dict(r) for r in d.execute(sql,args)]
# Names are presentation data. IDs remain the only lookup keys.
from topics import GROUPS

def batches(c,query,keys):
    keys=list(set(keys))
    for i in range(0,len(keys),400):
        part=keys[i:i+400]
        yield from c.execute(query.replace('@ids',','.join('?'*len(part))),part)

def trace_descriptions(d,c,turns):
    """Resolve headings only inside the original route and current visibility."""
    wanted={key_of(r):r for r in turns if r.get('words')!='已隐藏'
            and r.get('status') in ('已返回','无匹配','命中未加载','同会话已返回','候选待选','章节暂停或待核实','超时','检索异常')}
    if not wanted or not one(d,"select 1 from sqlite_master where type='table' and name='retrieval_traces'"):return
    timings={}
    labels=dict(start='启动',python='解释器',startup='启动至诊断',prepare='准备',lock='等待数据库写锁',search='检索与路由',verify='校验依据',commit='提交',receipt='回执',finish='诊断')
    for ev in batches(d,"select * from events where stage='入口计时' and t in (@ids)",[key[2] for key in wanted]):
        key=key_of(ev)
        if key not in wanted:continue
        if ev['result']=='最后阶段':
            phase=ev['detail'].split(' ')[0]
            timings[key]='最后阶段　'+labels.get(phase,'未知')
        else:
            try:values=json.loads(ev['detail'])
            except (ValueError,TypeError):continue
            if isinstance(values,dict):timings[key]='分段耗时（毫秒）　'+'，'.join(labels[k]+' '+str(v) for k,v in values.items() if k in labels and isinstance(v,int))
    for key,v in timings.items():wanted[key]['lookupDetails']=v
    routes={}
    ids=set()
    for r in batches(d,'select * from retrieval_traces where t in (@ids)',[k[2] for k in wanted]):
        key=key_of(r)
        if key not in wanted:continue
        try:
            payload=json.loads(r['details'])
            if payload.get('version')!=1:continue
            parts=[v for v in payload['routes'] if v['project'] in (key[0],'AgentTools')]
            ids.update(rec[0] for v in parts for rec in v['results'])
            routes[key]=parts
        except (KeyError,ValueError,TypeError,IndexError,AttributeError):continue
    articles={}
    for g in batches(c,"""select g.id,g.title,g.version,g.project,g.body from guides g
           join guide_modules m on m.id=g.m and m.project=g.project
           where g.id in (@ids) and g.state='published' and json_extract(m.settings,'$.enabled')=1""",ids):
        articles[g['id']]=(g['project'],g['version'],display(g['title']),
                           {z['key']:display(z['heading']) for z in json.loads(g['body'])})
    for key,parts in routes.items():
        descriptions=[timings[key]] if key in timings else []
        for v in parts:
            p=v['project']
            lines=['检索分区　'+('工具知识库' if p=='AgentTools' else '当前项目')]
            for field,name in [('core','核心词'),('aux','辅助词'),('required','必需标识符')]:
                if v.get(field):lines.append(name+'　'+'、'.join(v[field]))
            if v.get('reason'):lines.append('选择依据　'+display(v['reason']))
            if v.get('navigation'):lines.append('操作导航　'+display(v['navigation']))
            if v.get('note'):lines.append(v['note'])
            for i,version,section,why,result in sorted(v['results'],key=lambda row:row[4]=='相关候选'):
                article=articles.get(i)
                if not article or article[0]!=p or not usage.allowed(key[0],p,i):continue
                if article[1]!=version or section not in article[3]:
                    lines.append(result+'　文章版本已变化');continue
                lines.append(result+'　'+article[2]+' / '+article[3][section]+'\n  '+why)
            descriptions.append('\n'.join(lines))
        wanted[key]['lookupDetails']='\n\n'.join(descriptions)

@quiet
def add_traces(d,c,turns):
    trace_descriptions(d,c,turns)


def names_for_turns(d,c,turns):
    wanted={(r['p'],r['s'],r['t']):r for r in turns}
    index={}
    for turn in turns:
        hidden='敏感' in turn['status'] or turn.get('words')=='已隐藏'
        turn['question']='提问已隐藏' if hidden else '提问待索引'
    sessions={s for _,s,_ in wanted}
    if previews_ready(d):
        for r in batches(d,'select * from question_previews where s in (@ids)',sessions):
            turn=wanted.get(key_of(r))
            if turn and turn['question']=='提问待索引' and r['expires']>now():
                turn['question']=r['excerpt']
    for ev in batches(d,"select p,s,t,detail,k from events where stage='索引' and s in (@ids) order by seq",
                      [k[1] for k in wanted]):
        key=ev['p'],ev['s'],ev['t']
        if key in wanted and ev['detail']:
            wanted[key]['question']='提问已隐藏'
            index[key]=ev['detail'],ev['k']
    sources=[v[0] for v in index.values()]
    for src in batches(c,"select id,project,sid,tid,guid,title,user,answer,hash from sources where id in (@ids)",sources):
        key=src['project'],src['sid'],src['tid']
        if (not src['guid'] or src['guid']==DENY or not src['hash'] or
            index.get(key)!=(src['id'],src['id']+src['hash'])):
            continue
        if digest(src['project'],src['title'],src['user'],src['answer'])!=src['hash']:
            continue
        turn=wanted[key]
        turn['title']=display(src['title'])
        if '敏感' not in turn['status'] and turn.get('words')!='已隐藏':
            turn['question']=excerpt(src['user']) or '提问已隐藏'

def describe_items(c,reviews,changes=()):
    needed={u['id'] for u in reviews}
    for change in changes:
        item=change['item'] or ''
        if item.startswith('补充/'):
            continue
        item=item.removeprefix('cloud/')
        version=re.match(r'^v?(\d+)(?: |$)',change['new'] or '')
        if version and not item.startswith('map-'):
            change['topicKey']=(change['p'],item,version[1])
            needed.add(item)
    titles={}
    for table,ver in [('topics','version'),('cards','version'),('sources','substr(hash,1,12)')]:
        sql=f'select project,id,{ver} as version,title from {table} where id in (@ids)'
        if table=='sources':
            sql+=" and guid!='"+DENY+"'"
        for row in batches(c,sql,needed):
            titles[table,row['project'],row['id'],str(row['version'])]=display(row['title'])
    for row in batches(c,"select id,project,title from guides where id in (@ids)",needed):
        titles['guide',row['id']]=(row['project'],display(row['title']))
    for u in reviews:
        if ('guide',u['id']) in titles:
            project,title=titles['guide',u['id']]
            if usage.allowed(u['p'],project,u['id']):
                u['title']=title
                u['sourceProject']=project
                continue
        key=u['p'],u['id'],str(u['v'])
        tables=('sources',) if u.get('level')=='来源' else ('topics','cards')
        u['title']=next((titles[t,*key] for t in tables if (t,*key) in titles),'')
    for change in changes:
        if 'topicKey' in change:
            change['title']=titles.get(('topics',*change.pop('topicKey')),'')

def annotate(d,c,turns,reviews,changes,jobs):
    names_for_turns(d,c,turns)
    describe_items(c,reviews,changes)
    for job in jobs:
        # A stale job may point at a newer source with the same id.
        job['title']=display(job.pop('sourceTitle',None))


def ideas(reviews,turns,o):
    if not o['analysis'] or not o['enabled']:return []
    groups=defaultdict(list);out=[]
    for r in reviews:groups[r['p'],r['id'],r['v']].append(r)
    def add(title,why,rows):
        first=rows[0]
        out.append(dict(title=title,why=display(why,145),subject=first.get('title',''),p=first['p'],
                        item=first.get('id',''),v=first.get('v',''),
                        samples=[dict(p=a['p'],s=a.get('s',''),t=a['t']) for a in rows]))
    for (p,k,v),items in groups.items():
        rated=[x for x in items if x['rating'] not in ('未评估','验收核对')]
        no=[x for x in rated if x['rating']=='无帮助']
        if len(rated)>=o['minRated'] and len(no)>=o['misses']:
            add('疑似误匹配',f'{len(rated)} 条评价中 {len(no)} 条无帮助。核对触发词和适用场景。',no)
        miss=defaultdict(list)
        for r in rated:
            if r['rating']=='过时或错误' and re.search('依据[：:]\\s*[^…]{3,}',r['reason']):
                add('可能过时，待复核',r['reason'],[r])
            m=re.search(r'缺少[：:]\s*([^，。；…]{2,30})',r['reason'])
            if m:miss[m[1].strip()].append(r)
        for word,records in miss.items():
            if len(records)>=o['missing']:add('建议补充摘要','多次提到缺少 '+word,records)
    gaps=defaultdict(list)
    for x in turns:
        if x['status']=='无匹配' and x['words'] and x['words']!='已隐藏':gaps[x['p'],x['words'].split()[0]].append(x)
    for (p,word),rs in gaps.items():
        if len(rs)>=o['gaps']:add('可能有知识缺口','“'+word+'” 多轮未命中，核对需求后再补充主题。',rs)
    return out
def dashboard(d,c,p='',days=7):
    since=int(datetime.datetime.combine(datetime.date.today()-datetime.timedelta(days=days-1),datetime.time.min).timestamp())
    def fetch(table,extra=''):
        return rows(d,'select * from '+table+' where at>=? and (?="" or p=?) '+extra+' order by at desc',since,p,p)
    turns=fetch('turns')
    reviews=rows(d,'select u.* from usage_reviews u join turns r using(s,t,p) where r.at>=? and (?="" or r.p=?)',since,p,p)
    events=fetch('events',"and stage in ('草稿收集','提炼','草稿','备份','索引','模型','隔离','证据','入口','回答')")
    changes=fetch('changes')
    jobs=rows(c,"select j.state,j.tries,j.reason,j.due,s.id,s.project p,s.sid s,s.tid t,case when j.hash=s.hash then s.title end sourceTitle from jobs j join sources s on s.id=j.id where (?='' or s.project=?) and j.state in ('ready','running','retry','failed') and s.guid!=? order by j.tries desc,s.rank desc",p,p,DENY)
    annotate(d,c,turns,reviews,changes,jobs)
    add_traces(d,c,turns)
    opts=options_diag()
    projects=sorted({x[0] for x in c.execute('select distinct project from sources union select distinct project from topics')}|{x[0] for x in d.execute('select distinct p from turns union select distinct p from daily_stats where p!="全局"')})
    total=ob.stats(d)
    for r in d.execute('select * from daily_stats'):total[tuple(r)[:5]]+=r['n']
    historic=Counter()
    for (date,pr,item,v,metric),n in total.items():
        if not p or pr==p:historic[metric]+=n
    project_names={k:GROUPS.get(k,'未识别项目' if k=='Unknown' else '其他项目 '+str(i+1) if k.startswith('Other/') else display(k) or '未识别项目') for i,k in enumerate(projects)}
    dates={ (x['p'],x['s'],x['t']):x['at'] for x in turns }
    for r in reviews:r['at']=dates.get((r['p'],r['s'],r['t']))
    import review
    return dict(capture=review.panel(c,p,jobs,turns),projectNames=project_names,projects=projects,turns=turns,reviews=reviews,events=events,changes=changes,jobs=jobs,
        suggestions=ideas(reviews,turns,opts),analysis=opts['analysis'] and opts['enabled'],collect=opts['enabled'] and opts['collect'],
        heartbeat=load(DATA/'heartbeat.json',{}),fault=load(D/'last-fault.json',{}),historic=historic,
        phases=rows(d,"select at,stage,result,detail,ms,batch from events where p='全局' order by seq desc limit 15"),
        budget=one(c,'select count(*) from usage where day=?',day())[0],daily=cfg()['daily'],now=now(),
        maps=rows(c,"select id,flag,version from topic_cloud where id like 'map-%'"),
        backlog=len(list((D/'spool').glob('*.json'))))
def detail(d,c,p,s,t,raw=False,item='',version=''):
    row=one(d,'select * from turns where p=? and s=? and t=?',p,s,t)
    if not row:return {}
    ev=rows(d,'select at,stage,result,detail,ms,batch,k from events where p=? and s=? and t=? order by seq',p,s,t)
    if not raw:
        reviews=rows(d,'select * from usage_reviews where p=? and s=? and t=?',p,s,t)
        describe_items(c,reviews)
        import vpanel
        ev=[e for e in ev if e['stage'] not in ('草稿','草稿收集')]
        turn=dict(row)
        names_for_turns(d,c,[turn])
        add_traces(d,c,[turn])
        return dict(turn=turn,events=ev,reviews=reviews,usage=usage.counts(reviews),usageText=usage.totals(reviews),checks=vpanel.trace(c,p,s,t))
    out={'message':'当时原文不可用'}
    if item=='@draft':
        if not all(re.fullmatch('[a-f0-9-]{36}',k) for k in (s,t)):return out
        path=DATA/'inbox'/f'{s}_{t}.json'
        if not path.is_file() or path.is_symlink() or path.stat().st_size>32000:return out
        buf=path.read_bytes()
        if any(e['stage']=='草稿收集' and e['k']==hashlib.sha256(buf).hexdigest().upper() for e in ev):
            txt=buf.decode('utf-8-sig')
            if safe(txt):return dict(title='本轮收件箱草稿',content=txt)
        return out
    if item:
        records=rows(d,"select * from usage_reviews where p=? and s=? and t=? and id=? and (?='' or v=?)",p,s,t,item,version,version)
        if len(records)!=1:return out
        u=records[0]
        g=one(c,'select g.project,g.title,g.version,v.body from guides g join guide_versions v on v.id=g.id where g.id=? and cast(v.v as text)=?',item,u['v'])
        if g and usage.allowed(p,g['project'],item):
            text='\n\n'.join(sec['heading']+'\n'+sec['body'] for sec in json.loads(g['body']))
            if safe(text):
                return dict(title=g['title']+' · v'+u['v'],content=text,current=str(g['version'])!=u['v'])
            return out
        r=one(c,'select version,title,summary,body from topics where id=? and project=?',item,p)
        if r:
            out['current']='当前版本 v'+str(r['version'])
            if str(r['version'])==u['v']:return dict(title=r['title'],content=r['summary']+'\n\n'+'\n\n'.join(' · '.join(x) for x in json.loads(r['body'])))
        if u['level']=='来源':
            r=one(c,'select * from sources where project=? and id=? and guid!=?',p,item,DENY)
            if r and r['hash'][:12]==u['v']:return dict(title=r['title'],content=r['user']+'\n\n'+r['answer'])
        r=one(c,'select * from cards where project=? and id=?',p,item)
        if r and str(r['version'])==u['v']:return dict(title=r['title'],content=r['claim']+'\n'+r['reason'])
        return out
    for e in ev:
        if e['stage']!='索引':continue
        r=one(c,'select * from sources where project=? and sid=? and tid=? and id=? and guid!=?',p,s,t,e['detail'],DENY)
        if r and r['id']+r['hash']==e['k'] and digest(p,r['title'],r['user'],r['answer'])==r['hash']:
            return dict(title='当轮问答 · 本地索引',content='用户\n'+r['user']+'\n\nCodex\n'+r['answer'])
        if r:out['current']='来源已有新版本，未替代历史内容'
        break
    return out
class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def reply(self,b=b'',mime='text/plain',code=200):
        self.send_response(code)
        self.send_header('Content-Type',mime+'; charset=utf-8')
        self.send_header('Cache-Control','no-store')
        self.send_header('Content-Length',str(len(b)))
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Content-Security-Policy',"default-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'; style-src 'self' 'unsafe-inline'")
        self.end_headers();self.wfile.write(b)
    def do_POST(self):
        srv=self.server
        if self.path!='/api/guides':return self.reply(code=403)
        if self.headers.get('Host')!=srv.host or self.headers.get('Origin')!='http://'+srv.host or not options_diag()['panel']:return self.reply(code=403)
        if not secrets.compare_digest(self.headers.get('Authorization','').encode(),('Bearer '+srv.key).encode()):return self.reply(code=403)
        if self.headers.get('Content-Type')!='application/json' or self.headers.get('Transfer-Encoding'):return self.reply(code=400)
        try:
            n=int(self.headers['Content-Length'])
            if not 0<n<16384:return self.reply(code=400)
            d=json.loads(self.rfile.read(n))
            srv.last=time.monotonic()
            import guide_service,base
            with contextlib.closing(base.connect()) as c:
                result=guide_service.api(c,d)
            self.reply(json.dumps(result).encode(),'application/json')
        except (ValueError,RuntimeError) as e:self.reply(json.dumps(dict(error=str(e)[:140])).encode(),"application/json",409)
        except Exception:self.reply(code=409)
    def do_GET(self):
        srv=self.server
        if self.headers.get('Host')!=srv.host or self.headers.get('Origin','http://'+srv.host)!='http://'+srv.host:return self.reply(code=403)
        url=urllib.parse.urlsplit(self.path)
        if url.path in ('/','/panel.js','/panel-fast.js','/panel.css','/guides.js'):
            f=HERE/('panel.html' if url.path=='/' else url.path[1:])
            content=f.read_bytes()
            if url.path=='/':
                content=content.replace(b'/panel.js',b'/panel-fast.js')
            return self.reply(content,{'.js':'text/javascript','.css':'text/css','.html':'text/html'}[f.suffix])
        if not secrets.compare_digest(self.headers.get('Authorization','').encode(),('Bearer '+srv.key).encode()):return self.reply(code=403)
        if url.path not in ('/api/turn','/api/raw','/api/view','/api/summary'):return self.reply(code=404)
        try:
            if not options_diag()['panel']:return self.reply(code=403)
            srv.last=time.monotonic()
            q=dict(urllib.parse.parse_qsl(url.query,max_num_fields=8))
            if url.path=='/api/summary':
                import paneldata
                days=max(1,min(90,int(q.get('days','7'))))
                since=int(datetime.datetime.combine(datetime.date.today()-datetime.timedelta(days=days-1),datetime.time.min).timestamp())
                with contextlib.closing(open_db(True)) as d:
                    d.execute('begin')
                    summary=paneldata.aggregates(d,q.get('p',''),since)
                return self.reply(json.dumps(dict(stats=summary,now=now())).encode(),'application/json')
            if url.path=='/api/view':
                import paneldata
                payload=paneldata.response(q)
                return self.reply(json.dumps(payload,ensure_ascii=False,separators=(',',':')).encode(),'application/json')
            p=q.get('p','')
            with contextlib.closing(open_db(True)) as d,contextlib.closing(readkb()) as c:
                d.execute('begin');c.execute('begin')
                if q.get('item'):
                    # Only a version actually recorded for this turn may be replayed.
                    if url.path!='/api/raw' or not re.fullmatch(r'[1-9][0-9]{0,8}',q.get('v','')):return self.reply(code=404)
                    g=one(c,"select project from guides where id=? and state='published'",q['item'])
                    if not g or not usage.allowed(p,g[0],q['item']):return self.reply(code=404)
                    r=detail(d,c,p,q.get('s',''),q.get('t',''),True,q['item'],q['v'])
                    if 'content' not in r:return self.reply(code=404)
                else:r=detail(d,c,p,q.get('s',''),q.get('t',''),url.path=='/api/raw',q.get('item',''),q.get('v',''))
            self.reply(json.dumps(r,ensure_ascii=False).encode(),'application/json')
        except ConnectionError:return  # Browser cancelled a superseded request.
        except Exception:self.reply(code=503)
def stop():
    if PORTFILE.exists():STOPFILE.touch()

def serve(no_browser=False,idle=None,*,resume_pid=None):
    D.mkdir(parents=True,exist_ok=True)
    if not options_diag()['panel']:return
    with (D/'viewer.lock').open('a+b') as f:
        f.seek(0)
        try:msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
        except OSError:
            for _ in range(30):
                info=load(PORTFILE,{})
                if info and type(info.get('port'))==int and re.fullmatch(r'[\w-]{43}',info.get('key','')):
                    if not no_browser:webbrowser.open('http://127.0.0.1:'+str(info['port'])+'/#'+info['key'])
                    return
                time.sleep(.1)
            return
        if not DB.exists():open_db().close()
        cleanup_previews()
        # A verified local viewer upgrade can keep an open tab connected.
        port=0
        session=None
        if resume_pid is not None:
            info=load(PORTFILE,{})
            if (info.get('pid')!=resume_pid or not isinstance(info.get('port'),int)
                or not 1024<=info['port']<=65535 or not re.fullmatch(r'[\w-]{43}',info.get('key',''))):
                raise ValueError('viewer session changed')
            port=info['port']
            session=info['key']
        with http.server.ThreadingHTTPServer(('127.0.0.1',port),Handler) as srv:
            srv.timeout=1;srv.host='127.0.0.1:'+str(srv.server_port);srv.key=session or secrets.token_urlsafe(32)
            srv.last=time.monotonic()
            STOPFILE.unlink(missing_ok=True)
            save(PORTFILE,dict(port=srv.server_port,key=srv.key,pid=os.getpid()))
            try:
                if not no_browser:webbrowser.open('http://'+srv.host+'/#'+srv.key)
                last=None
                while not STOPFILE.exists() and options_diag()['panel']:
                    # Hidden tabs stop polling. Keep their port and key, but pause spool scans.
                    current=time.monotonic()
                    elapsed=current-srv.last
                    if idle is not None and elapsed>=idle:break
                    if elapsed<30 and (last is None or current-last>2):
                        drain(100);last=time.monotonic()
                    srv.handle_request()
            finally:
                PORTFILE.unlink(missing_ok=True)
                STOPFILE.unlink(missing_ok=True)
if __name__=='__main__':
    if '--stop' in sys.argv:
        stop()
        for _ in range(50):
            if not STOPFILE.exists():break
            time.sleep(.1)
        else:sys.exit('Viewer did not acknowledge stop')
    else:serve(no_browser='--headless' in sys.argv,idle=5 if '--test-idle' in sys.argv else None)

