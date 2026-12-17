"""Only project notebooks participate in cloud sync."""
from topics import *
from topic_sync import send_topics,check_account

def probe(c,w):
    check_account(c,w)
    result={}
    for group in GROUPS.values():
        b=get(c,'topicbook:'+group)
        if not b:continue
        if b==MAN or w.call('openTopics',group=group,expected=b,create=False)!=b:
            raise ValueError('project pin mismatch')
        result[group]=len(w.call('list',b))
    return dict(accountVerified=True,notebooks=result)

def sync(c,w,cap=10):
    check_account(c,w)
    if not get(c,'topics'):raise ValueError('topic mode required')
    return dict(topics=send_topics(c,w,cap))

