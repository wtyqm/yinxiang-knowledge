"""Local query analysis. No session text or per-project lexicon is cached."""
import json
import re


# Compound names may also consist of independent words. Preserve both the
# original phrase (exact tier) and its constituents (strict conjunction).
BASIC = set("""
全局搜索 关键词搜索 关键词 检索词 当前目录 目录 多级目录 知识列表 浏览 目录树
移动 移动机制 指定收录 收录 待处理 角色 交互 进入 退出 动画 动作 混合 过渡 对齐 位置 修正 胶囊体 播放 退出点
镜头 相机 状态栈 状态 灵敏度 切换 操作 参数 管理 入座 起身 接近 策略 点击 距离
大世界 客户端 内存 性能 优化 采集 发布 复核 增量 云端 同步 备份 保护 冲突
知识库 知识中心 检索 提炼 注入 上下文 加载 召回 自动检索 更新详情 知识检索
专题 知识卡片 跨项目 影子模式 目录 检索机制 技术详情 方案 审批 提问 分词 最近对话 自动回正 命中 来源 索引 自动 手动 路由 作用 处理 规则 资源 专业术语
""".split())
# Syntax and requests for explanation do not provide independent evidence.
FILL = set("""
请 帮我 帮忙 看看 看一下 请问 怎么 如何 为什么 哪个 什么 是否 能否 可以 希望 我想 需要
一下 未能 没有 未命中 没有命中 没命中 没查到 这个 那个 这条 这里 当前 刚才 上面 之前 相关 关于 有关 详细 具体 最近
请帮我 分析 说明 解释 介绍 查看 查询 查一下 查找 搜一下 搜索 支持 限定 使用 显示 设计
的 了 吗 呢 啊 在 与 和 及 时 是 有 中 里 把 给我 你 我
系统 功能 模块 代码 机制 流程 实现 配置 开发 原因 问题 检查 修复 改进 哪里 有哪些 哪些 介绍一下 看下 请教 想知道 为什么会 是否可以 的时候 这里 那里 怎么办 项目
""".split())
FIND = re.compile(r'[a-z_][a-z0-9_]*(?:\.[a-z0-9_]+)*|[0-9]+(?:\.[0-9]+)?|[\u4e00-\u9fff]+',re.I)
IDENT = re.compile(r'[a-z0-9_]',re.I)

def contains(text, word):
    if IDENT.match(word):
        return re.search(r'(?<![a-z0-9_])'+re.escape(word)+r'(?![a-z0-9_])',text) is not None
    return word in text

def lexicon(c, project):
    words=set(BASIC)
    for settings,terms in c.execute("""select m.settings,g.terms from guide_modules m left join
        guides g on g.m=m.id and g.project=m.project and g.state='published'
        where m.project=? and json_extract(m.settings,'$.enabled')=1""",(project,)):
        cfg=json.loads(settings)
        for text in (cfg.get('terms',''),cfg.get('name',''),terms or ''):
            words.update(w.casefold() for w in text.split() if 2<=len(w)<=64)
    return words

class Query:
    def __init__(self,literal,keys,labels):
        self.literal=literal
        self.keys=keys
        self.labels=labels

    def tier(self,text):
        text=text.casefold()
        if self.literal and contains(text,self.literal):return 2
        if self.keys and all(contains(text,w) for w in self.keys):return 1
        return 0

def analyse(q, words):
    literal=q.strip().casefold()
    # Only strip request wrappers at the boundaries of a sentence. A
    # preposition inside an unfamiliar noun is part of that noun.
    core=re.sub(r'^(?:请问|请|帮我|我想|给我|用知识库|查一下|搜索一下|关于|看看|查看|说明一下|分析一下|项目中|在|如何做|怎么做|通过知识库|使用知识库)+','',literal)
    core=re.sub(r'(?:是?怎么回事|不起作用|是因为什么|可以吗|怎么办|不生效)$','',core.rstrip('？?。！! '))

    core=re.sub(r'(?:没(?:有)?|未能?|无法|漏)(检索|召回|加载|查)到?',r'\1',core)
    core=re.sub('知识库(?:的)?(?:里|中)?(?:检索一下|帮我查|查一下|搜索一下|查找|搜索)','',core)
    keys,labels={},{}
    known=words|FILL
    widths=sorted({len(w) for w in known if not IDENT.match(w)},reverse=True)
    def add(w):
        if w in FILL or not w:return
        keys[w]=None
        if w in words:
            labels[w]=None
    for match in FIND.finditer(core):
        chunk=match.group()
        if IDENT.match(chunk):
            add(chunk)
            # Preserve case for user-facing code identifiers.
            original=q.strip()[literal.find(chunk):literal.find(chunk)+len(chunk)]
            if re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{2,30}',original) and (chunk in words or re.search(r'[a-z][A-Z]|_[a-zA-Z]',original)):
                labels.pop(chunk,None)
                labels[original]=None
            continue
        i=start=0
        while i<len(chunk):
            w=next((chunk[i:i+n] for n in widths if i+n<=len(chunk) and chunk[i:i+n] in known),None)
            if not w or (w in FILL and len(w)==1 and start<i and i+1<len(chunk) and
                         not any(chunk.startswith(t,i+1) for t in known)):
                i+=1
                continue
            add(chunk[start:i])
            # Split a compound only when independent known concepts cover it.
            split=next(((w[:j],w[j:]) for j in range(len(w)-2,1,-1)
                        if w[:j] in words and w[j:] in words and w[j:] not in FILL),None)
            if split and w not in FILL:
                for part in split:keys[part]=None
                labels[w]=None
            else:add(w)
            i+=len(w)
            start=i
        add(chunk[start:])
    return Query(literal,tuple(keys),tuple(labels))

def snippet(text,query,tier):
    text_lower=text.casefold()
    tokens=[query.literal] if tier==2 else query.keys
    # Keep the matching words visible even when the section spans paragraphs.
    ranges=[]
    for token in tokens:
        index=text_lower.find(token)
        if index>=0:ranges.append((max(0,index-32),min(len(text),index+len(token)+44)))
    spans=[]
    for a,b in sorted(ranges):
        if spans and a<=spans[-1][1]:spans[-1]=(spans[-1][0],max(b,spans[-1][1]))
        else:spans.append((a,b))
    return ' … '.join(text[a:b] for a,b in spans)[:900]

