from topics import *
from validation import may_send,history
def render(c,r):
    k=r['id'];label=r['label']
    rows=[['k',r['project']+'  ·  '+label+'  ·  '+datetime.date.fromtimestamp(r['stamp']).isoformat()],['h','工作摘要'],['p',r['summary']],['h','分析与验证']]
    for heading,para in json.loads(r['body']):
        rows.extend([['k',heading],['p',para]])
    rel=[]
    for dest,title in relations(c,r):
        if health(c,topic(c,dest))!='active' or not may_send(c,topic(c,dest)):continue
        cl=cloud(c,dest)
        if cl and not cl['flag']:rel.append(['a',title,cl['guid']])
        elif dest in json.loads(r['links']):rel.append(['p',title])
    if rel:rows.extend([['h','关联主题'],*rel])
    rows.append(['h','原始资料'])
    seen=set()
    for s in sources(c,r):
        if not s:raise ValueError('stale source')
        if s['guid'] in seen:continue
        seen.add(s['guid'])
        if history(r) or s['kind']=='fragment' or not s['book']:
            rows.append(['p','原始证据仅在本地知识库中回查。']);continue
        name={'manual':'个人精选','mirror':'会话备份','archive':'历史档案'}.get(s['kind'],'原始记录')
        text=name+' · '+brief(s['title'],90)+' · '+s['id']
        if s['book']:rows.append(['a',text,s['guid']])
        else:rows.append(['p',text])
    rows.extend([['h','检索词'],['p',r['tags']]])
    prev=cloud(c,k)
    if prev:rows.append(['a','上一版',prev['guid']])
    return rows
def track(c,k,n,text,v,b,other='',flag=''):
    with c:
        cl=cloud(c,k)
        if cl:c.execute('insert into topic_log values(?,?,?)',(k,now(),pack(dict(cl))))
        c.execute('replace into topic_cloud values(?,?,?,?,?,?,?,?)',(k,b,n['id'],n['rev'],text,v,other,flag))
def publish(c,w,b,notes,k,v,title,rows):
    name=f'{title} 〔主题 {k} · {v}〕'
    txt='\n'.join(x[1] for x in rows)
    if not trusted(name+'\n'+txt):raise ValueError('blocked')
    matches=[n for n in notes.values() if n['title']==name]
    if len(matches)>1:raise ValueError('ambiguous')
    n=matches[0] if matches else w.call('publish',b,title=name,rows=rows)
    x=w.call('get',b,id=n['id'])
    read=plain(x.get('body',''))
    ok=(x['id']==n['id'] and x['book']==b and x['title']==name and x['active'] and x['rev']>=n.get('rev',0) and txt==read and not x['resources'] and x.get('links')==[l[2] for l in rows if l[0]=='a'])
    track(c,k,x,txt,v,b,'' if ok else clean(read),'' if ok else 'conflict')
    import diagnostics
    diagnostics.publications[k]=('写入并回读' if not matches else '已有版本回读') if ok else '回读冲突'
    if not ok:raise ValueError('readback')
    return not matches
def refresh(c,w,b,notes):
    count=0
    for cl in c.execute('select * from topic_cloud where book=?',(b,)).fetchall():
        n=notes.get(cl['guid']);k=cl['id']
        if not n:
            if cl['flag']!='unavailable':
                with c:c.execute("update topic_cloud set flag='unavailable' where id=?",(k,))
            continue
        if n['rev']==cl['rev'] and cl['flag']!='unavailable':continue
        if k.startswith('map-') and not cl['flag'] and get(c,k+':pending'):
            from knowledge_map import confirm_map
            if confirm_map(c,w,b,k,n['id']):continue
        x=w.call('get',b,id=n['id'])
        read=plain(x.get('body',''))
        r=topic(c,k)
        flag='conflict' if not r or not trusted(read) or x['resources'] or r['version']!=cl['version'] else 'review'
        track(c,k,x,cl['base'],cl['version'],b,clean(read) if trusted(read) else '',flag)
        count+=1
    return count
def check_account(c,w):
    expected=get(c,'accountHash')
    if not re.fullmatch('[a-f0-9]{64}',expected) or getattr(w,'account',None)!=expected:
        raise ValueError('unverified account')
def send_topics(c,w,cap=10):
    opt=cfg()
    if not opt['sync'] or not get(c,'topics') or get(c,'verifyNoPublish')=='1':return {}
    check_account(c,w)
    count=dict(pulled=0,pushed=0)
    for p,g in GROUPS.items():
        group=c.execute('select * from topics where project=? order by rowid',(p,)).fetchall()
        group=[r for r in group if health(c,r)=='active' and may_send(c,r)]
        if not group and not cloud(c,'map-'+g):continue
        tag='topicbook:'+g
        expected=get(c,tag)
        if not expected and not opt['write']:continue
        b=w.call('openTopics',group=g,create=opt['write'],expected=expected)
        if not b or (expected and b!=expected) or b==MAN:
            if expected:
                with c:c.execute("update topic_cloud set flag='unavailable' where book=?",(expected,))
            continue
        if not expected:
            with c:put(c,tag,b)
        notes={n['id']:n for n in w.call('list',b)}
        count['pulled']+=refresh(c,w,b,notes)
        if not opt['write']:continue
        for r in group:
            k=r['id'];cl=cloud(c,k)
            if count['pushed']>=cap:break
            if cl and (cl['flag'] or cl['version']>=r['version']):continue
            r=topic(c,k)
            if not r or health(c,r)!='active' or not may_send(c,r):continue
            count['pushed']+=publish(c,w,b,notes,k,r['version'],r['title'],render(c,r))
        if get(c,'knowledgeMap'):
            if count['pushed']<cap:
                from knowledge_map import sync_map
                status=sync_map(c,w,b,notes,p)
                count.setdefault('maps',{})[g]=status
                count['pushed']+=int(status in ('created','updated'))
            continue
        # Legacy mode only.
        catalog='index-'+g
        if len(group)>=3 and not cloud(c,catalog) and count['pushed']<cap and all(cloud(c,r['id']) and not cloud(c,r['id'])['flag'] for r in group):
            rows=[['h',p+' · 主题导航'],['p',day()+' 的主题快照。点标题进入正文，原始记录在各篇末尾。历史观察需结合当前版本复核。后续新增内容可在本笔记本直接搜索。']]
            for r in group:
                rows.extend([['a',r['title'],cloud(c,r['id'])['guid']],['p',r['label']+' · '+r['summary'].split('。')[0]+'。']])
            count['pushed']+=publish(c,w,b,notes,catalog,1,'00 '+p+' 主题导航 · '+day(),rows)
    put(c,'lastSync',now());c.commit()
    return count
def review_topic(c,p,k,use_remote=False,add='',reject=False,source=''):
    r=topic(c,k)
    if not r or r['project']!=p:raise ValueError('scope')
    cl=cloud(c,k)
    if health(c,r) in ('stale','conflict','unavailable'):raise ValueError('check source and revisions')
    if cl and cl['flag'] and not use_remote:raise ValueError('review remote')
    body=json.loads(r['body']);refs=json.loads(r['refs']);members=json.loads(r['members']);links=json.loads(r['links'])
    summary=r['summary'];label='人工复核'
    if use_remote:
        if not cl or cl['flag']!='review':raise ValueError('review only')
        m=re.search(r'\n工作摘要\n(.+?)\n分析与验证\n(.+?)\n(?:关联主题|原始资料)\n',cl['other'],re.S)
        if not m:raise ValueError('section headings')
        summary=' '.join(m[1].split())
        body=[['印象笔记修订',' '.join(m[2].split())]]
    elif add:
        item=one(c,"select * from supplements where id=? and card=? and source=? and state='pending'",k,add,source)
        card=one(c,'select * from cards where id=? and project=?',add,p)
        if not item or not card or card['state'] not in ('accepted','verified','candidate') or not one(c,'select 1 from sources where id=? and hash=? and project=?',item['source'],item['hash'],p):raise ValueError('invalid supplement')
        c.execute('update supplements set state=? where id=? and card=? and source=?',('rejected' if reject else 'merged',k,add,item['source']))
        if reject:return
        x=json.loads(item['payload'])
        body.append([card['title'],x['summary']+' '+x['detail']])
        refs[item['source']]=item['hash'];members[add]=card['version']
        for dst in x.get('related','').split()[:4]:
            if dst!=k and dst not in links and one(c,'select 1 from topics where id=? and project=?',dst,p):links.append(dst)
        label=r['label']
    elif r['state']!='candidate':raise ValueError('no pending review')
    store_topic(c,k,p,r['title'],r['tags'],label,summary,body,refs,members,links,r['state'] if add else 'active')
    if add and not use_remote and get(c,'knowledgeMap'):
        from knowledge_map import proposal
        s=one(c,'select * from sources where id=?',item['source'])
        proposal(c,k,topic(c,k),s,links,x.get('connections',''))
    if use_remote:
        c.execute("update topic_cloud set version=?,base=other,other='',flag='' where id=?",(r['version']+1,k))

