"""Bounded rule-based prototype; all movies are fictional fixtures."""
import json
import re
import uuid
from datetime import datetime, timezone, timedelta

GENRES = ['科幻', '喜剧', '动画', '悬疑', '恐怖', '剧情']
MOVIES = [
    dict(id='F01', title='星海回声', genre='科幻', duration=85, year=2024, color='space', tagline='在宇宙尽头，收到一封来自昨天的信。'),
    dict(id='F02', title='第七颗行星', genre='科幻', duration=118, year=2025, color='planet', tagline='一段穿越星际的寻找，也是一场自我重逢。'),
    dict(id='F03', title='周末奇遇', genre='喜剧', duration=80, year=2023, color='sun', tagline='一次走错站的旅行，一群恰好遇见的人。'),
    dict(id='F04', title='小镇放映室', genre='喜剧', duration=90, year=2024, color='town', tagline='小镇最后一家电影院，迎来最热闹的夏天。'),
    dict(id='F05', title='时间之外', genre='科幻', duration=None, year=2025, color='time', tagline='当每个人的时间开始以不同速度流动。'),
    dict(id='F06', title='午夜来信', genre='恐怖', duration=88, year=2023, color='night', tagline='每天午夜，门下都会出现一封没有署名的信。'),
    dict(id='F07', title='云端邮局', genre='动画', duration=86, year=2024, color='cloud', tagline='一位小小邮差，替云朵送出未说完的话。'),
    dict(id='F08', title='消失的车站', genre='悬疑', duration=96, year=2025, color='night', tagline='列车停靠的地方，地图上却从未存在。'),
    dict(id='F09', title='夏日留声', genre='剧情', duration=108, year=2022, color='town', tagline='循着一盘旧磁带，重新听见故乡的夏天。'),
    dict(id='F10', title='月亮便利店', genre='动画', duration=78, year=2025, color='planet', tagline='夜幕降临，奇妙的客人们推开同一扇门。'),
    dict(id='F11', title='好运交换所', genre='喜剧', duration=102, year=2024, color='sun', tagline='当好运也能交换，你会留下什么？'),
    dict(id='F12', title='最后一束光', genre='科幻', duration=89, year=2023, color='space', tagline='漫长的极夜里，一支小队守护着最后的光。'),
]
SCHEMA = '''
CREATE TABLE IF NOT EXISTS v1_sessions(id TEXT PRIMARY KEY,user_id TEXT NOT NULL,task_id TEXT NOT NULL,title TEXT NOT NULL,created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS v1_messages(id TEXT PRIMARY KEY,user_id TEXT NOT NULL,session_id TEXT NOT NULL,role TEXT NOT NULL,content TEXT NOT NULL,payload TEXT NOT NULL DEFAULT '{}',created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS v1_memories(id TEXT PRIMARY KEY,user_id TEXT NOT NULL,task_id TEXT,kind TEXT NOT NULL,target TEXT NOT NULL,predicate TEXT NOT NULL,content TEXT NOT NULL,source TEXT NOT NULL,source_id TEXT,status TEXT NOT NULL DEFAULT 'active',expires_at TEXT,created_at TEXT NOT NULL,updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS v1_changes(id INTEGER PRIMARY KEY AUTOINCREMENT,user_id TEXT NOT NULL,memory_id TEXT NOT NULL,action TEXT NOT NULL,created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS v1_requests(user_id TEXT NOT NULL,request_id TEXT NOT NULL,result TEXT NOT NULL,PRIMARY KEY(user_id,request_id));
CREATE INDEX IF NOT EXISTS v1_memory_owner ON v1_memories(user_id,status);
CREATE INDEX IF NOT EXISTS v1_messages_owner_session ON v1_messages(user_id,session_id);
'''

def now(): return datetime.now(timezone.utc).isoformat()
def uid(): return uuid.uuid4().hex
def rows(db, sql, args=()): return [dict(r) for r in db.execute(sql, args).fetchall()]

def create_session(db, user, task=None):
    s = dict(id=uid(), user_id=user, task_id=task or uid(), title='新的选片对话', created_at=now())
    db.execute('INSERT INTO v1_sessions VALUES(:id,:user_id,:task_id,:title,:created_at)', s)
    return s

def expire(db, user):
    db.execute("UPDATE v1_memories SET status='expired',updated_at=? WHERE user_id=? AND status='active' AND expires_at IS NOT NULL AND expires_at<=?", (now(), user, now()))

def memories(db, user):
    expire(db, user)
    return rows(db, 'SELECT * FROM v1_memories WHERE user_id=? ORDER BY created_at DESC', (user,))

def change(db, user, mid, action):
    db.execute('INSERT INTO v1_changes(user_id,memory_id,action,created_at) VALUES(?,?,?,?)', (user, mid, action, now()))

def description(kind, target, predicate):
    if target == 'duration': return f'本次时长不超过 {predicate} 分钟'
    return {'likes':'喜欢', 'dislikes':'不喜欢', 'seen':'看过', 'not_seen':'没看过', 'wants':'想看', 'requires':'本次只看', 'excludes':'本次不看'}[predicate] + target

def validate_fact(kind, target, predicate):
    allowed = {'preference': ['likes','dislikes'], 'watched':['seen','not_seen'], 'plan':['wants'], 'temporary':['requires','excludes'], 'feedback':['likes','dislikes']}
    if kind not in allowed: raise ValueError('不支持的记忆类别')
    if kind == 'temporary' and target == 'duration':
        if not str(predicate).isdigit() or not 1 <= int(predicate) <= 600: raise ValueError('时长应为 1–600 分钟')
    elif predicate not in allowed[kind]: raise ValueError('记忆类别与关系不匹配')
    if target != 'duration' and target not in GENRES + [m['title'] for m in MOVIES]: raise ValueError('请选择演示库中的类型或电影')
    if kind in ('watched','plan','feedback') and target not in [m['title'] for m in MOVIES]: raise ValueError('这类记忆需要指定电影')

def save_fact(db, user, session, kind, target, predicate, source, source_id=None, correction=False):
    validate_fact(kind, target, predicate)
    task = session['task_id'] if kind == 'temporary' else None
    existing = rows(db, "SELECT * FROM v1_memories WHERE user_id=? AND kind=? AND target=? AND task_id IS ? AND status='active'", (user, kind, target, task))
    for old in existing:
        if old['predicate'] == predicate: return old['id'], 'unchanged'
    for old in existing:
        db.execute('UPDATE v1_memories SET status=?,updated_at=? WHERE id=?', ('retracted' if correction else 'superseded',now(),old['id']))
        change(db,user,old['id'],'retracted' if correction else 'superseded')
    stamp = now(); expiry = None
    if task:
        local = datetime.now(timezone(timedelta(hours=8)))
        expiry = (local + timedelta(days=1)).replace(hour=0,minute=0,second=0,microsecond=0).astimezone(timezone.utc).isoformat()
    fact = dict(id=uid(),user_id=user,task_id=task,kind=kind,target=target,predicate=predicate,content=description(kind,target,predicate),source=source,source_id=source_id,status='active',expires_at=expiry,created_at=stamp,updated_at=stamp)
    db.execute('INSERT INTO v1_memories VALUES(:id,:user_id,:task_id,:kind,:target,:predicate,:content,:source,:source_id,:status,:expires_at,:created_at,:updated_at)', fact)
    action = 'updated' if existing else 'added'; change(db,user,fact['id'],action)
    return fact['id'], action

def extract(text, previous):
    facts = []
    last_movie = None
    for clause in re.split(r'[，。！；!?;\n]|但是|但|而且',text):
        if re.search(r'朋友|妈妈|爸爸|同事|他喜欢|她喜欢',clause): continue
        targets = [g for g in GENRES if g in clause] + [m['title'] for m in MOVIES if m['title'] in clause]
        explicit_movies = [t for t in targets if t not in GENRES]
        if explicit_movies: last_movie = explicit_movies[-1]
        if not targets and last_movie and ('它' in clause or '还没看过' in clause): targets = [last_movie]
        if not targets:
            order = re.search(r'第([一二三123])部',clause)
            idx = {'一':0,'二':1,'三':2,'1':0,'2':1,'3':2}.get(order.group(1),0) if order else 0
            if previous and (order or '这部' in clause or '它' in clause) and idx < len(previous): targets = [previous[idx]['title']]
        for target in targets:
            is_movie = target not in GENRES
            temporary = bool(re.search(r'今晚|今天|这次|本次|只看|只选|只推荐|不要|不看',clause))
            negative = bool(re.search(r'不喜欢|不再喜欢|不爱|讨厌',clause))
            if temporary and not is_movie:
                if re.search(r'不要|不看|不喜欢|排除',clause): facts.append(('temporary',target,'excludes'))
                elif re.search(r'看|选|推荐|喜欢',clause): facts.append(('temporary',target,'requires'))
            elif negative or '喜欢' in clause:
                facts.append(('feedback' if is_movie else 'preference',target,'dislikes' if negative else 'likes'))
            if is_movie:
                if re.search(r'没看过|未看过|还没看',clause): facts.append(('watched',target,'not_seen'))
                elif '看过' in clause: facts.append(('watched',target,'seen'))
                if '想看' in clause: facts.append(('plan',target,'wants'))
    titles = [m['title'] for m in MOVIES if m['title'] in text]
    if len(titles)==1 and re.search(r'但还?没看过', text): facts.append(('watched',titles[0],'not_seen'))
    duration = re.search(r'(\d{1,3})\s*分钟(?:以内|以下)?',text)
    if duration and not re.search(r'多长|多少|吗|？',text): facts.append(('temporary','duration',duration.group(1)))
    return list(dict.fromkeys(facts))

def recommend(active, offset=0):
    candidates = []
    for movie in MOVIES:
        excluded = False
        for m in active:
            if m['kind']=='temporary':
                excluded |= (m['target']=='duration' and (movie['duration'] is None or movie['duration']>int(m['predicate'])))
                excluded |= m['predicate']=='excludes' and movie['genre']==m['target']
                excluded |= m['predicate']=='requires' and movie['genre']!=m['target']
            if m['kind']=='watched' and m['predicate']=='seen' and m['target']==movie['title']: excluded=True
        if excluded: continue
        evidence = [m for m in active if m['target'] in (movie['genre'],movie['title']) and m['kind'] in ('preference','feedback')]
        score = sum(3 if m['predicate']=='likes' else -4 for m in evidence)
        reasons = [m['content'] for m in evidence if m['predicate']=='likes'] + [m['content'] for m in active if m['kind']=='temporary']
        if not reasons: reasons = ['从演示片库中探索不同选择']
        candidates.append((score,{**movie,'reasons':reasons,'memory_ids':[m['id'] for m in evidence]+[m['id'] for m in active if m['kind']=='temporary']}))
    candidates.sort(key=lambda x:-x[0])
    if not candidates: return []
    offset %= len(candidates)
    return [x[1] for x in (candidates[offset:]+candidates[:offset])[:3]]

def chat(db,user,session,text,request_id):
    old = db.execute('SELECT result FROM v1_requests WHERE user_id=? AND request_id=?',(user,request_id)).fetchone()
    if old: return json.loads(old[0])
    expire(db,user)
    history = rows(db,"SELECT * FROM v1_messages WHERE user_id=? AND session_id=? ORDER BY created_at",(user,session['id']))
    previous = []
    for msg in history:
        cards=json.loads(msg['payload']).get('recommendations',[])
        if cards: previous=cards
    mid=uid()
    db.execute('INSERT INTO v1_messages VALUES(?,?,?,?,?,?,?)',(mid,user,session['id'],'user',text,'{}',now()))
    if not history: db.execute('UPDATE v1_sessions SET title=? WHERE id=?',(text[:20],session['id']))
    querying = bool(re.search(r'我.*(?:喜欢什么|什么类型|什么口味|偏好是什么|记得|态度)|我的记忆|之前说',text)) and '推荐' not in text
    changes=[]
    if not querying and not any(word in text for word in ['删除', '忘掉']):
        for kind,target,predicate in extract(text,previous):
            fid,action=save_fact(db,user,session,kind,target,predicate,text,mid,'说错' in text or '纠正' in text)
            if action!='unchanged': changes.append(dict(id=fid,action=action))
    active=[m for m in memories(db,user) if m['status']=='active' and (m['task_id'] is None or m['task_id']==session['task_id'])]
    used=[m['id'] for m in active]; cards=[]
    if querying:
        prefs=[m['content'] for m in active if m['kind'] in ('preference','feedback')]
        reply='你明确告诉过我：'+ '、'.join(prefs)+'。' if prefs else '目前没有你本人明确表达的有效偏好记录。你可以告诉我：“我喜欢科幻片”。'
    elif ('叫什么' in text or '多长' in text or '时长' in text and '？' in text) and not changes:
        index = 1 if '第二' in text else 2 if '第三' in text else 0
        movie=next((m for m in MOVIES if m['title'] in text),None)
        if not movie and index<len(previous): movie=previous[index]
        reply=(f'《{movie["title"]}》的演示资料时长为 {movie["duration"]} 分钟。' if movie['duration'] else f'《{movie["title"]}》的时长资料缺失，暂时不能确认是否符合时长限制。') if movie else '请指定演示片名，或先获取一组推荐。'
    elif '删除' in text or '忘掉' in text:
        reply='请在“我的记忆”中找到对应记录并删除，避免误删其他信息。'
    elif any(x in text for x in ['推荐','换一批','找一部','选一部','看什么']) or any(m['kind']=='temporary' for m in active) or changes:
        offset = 0
        if '换一批' in text and previous:
            offset=3 if [m['id'] for m in recommend(active)]==[m['id'] for m in previous] else 0
        cards=recommend(active,offset)
        reply=('已根据当前有效的记忆，为你挑选了这些电影。' if active else '先从这些电影开始探索；告诉我你的偏好，下次选择会更贴近你。') if cards else '演示片库中没有符合全部条件的电影。我保留了你的要求；你可以调整时长或类型后再试。'
        if changes: reply='已保存你的明确表达。'+reply
    else:
        reply='我能记录明确的电影偏好、想看和看过状态，以及本次类型与时长要求。试试“我喜欢科幻片，推荐几部电影”。他人的喜好不会保存为你的偏好。'; used=[]
    payload=dict(recommendations=cards,used_memory_ids=used,memory_changes=changes)
    db.execute('INSERT INTO v1_messages VALUES(?,?,?,?,?,?,?)',(uid(),user,session['id'],'assistant',reply,json.dumps(payload,ensure_ascii=False),now()))
    result=dict(reply=reply,**payload)
    db.execute('INSERT INTO v1_requests VALUES(?,?,?)',(user,request_id,json.dumps(result,ensure_ascii=False)))
    return result
