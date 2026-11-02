"""Live development checks, isolated from the application database."""
import sqlite3
import time
from . import engine as e

def run_checks():
    start=time.perf_counter(); results=[]
    def run(name,detail,test):
        db=sqlite3.connect(':memory:');db.row_factory=sqlite3.Row;db.executescript(e.SCHEMA)
        try:
            test(db)
            results.append(dict(name=name,detail=detail,passed=True))
        except Exception as exc: results.append(dict(name=name,detail=str(exc) or '断言未满足',passed=False))
        finally: db.close()
    def say(db,s,text,key=None): return e.chat(db,s['user_id'],s,text,key or e.uid())
    def facts(db): return [m for m in e.memories(db,'A') if m['status']=='active']
    def cross(db):
        s=e.create_session(db,'A');say(db,s,'我喜欢科幻片');s2=e.create_session(db,'A');r=say(db,s2,'按我的口味推荐电影')
        assert r['recommendations'][0]['genre']=='科幻';assert len(facts(db))==1
    run('跨对话恢复长期偏好','新会话读取原有科幻偏好，推荐首位为科幻；没有重复保存。',cross)
    def temp(db):
        s=e.create_session(db,'A');say(db,s,'我喜欢科幻片');r=say(db,s,'今晚只看喜剧，90分钟以内')
        assert all(m['genre']=='喜剧' and m['duration']<=90 for m in r['recommendations'])
        s2=e.create_session(db,'A');r=say(db,s2,'推荐电影');assert r['recommendations'][0]['genre']=='科幻'
    run('临时条件与任务隔离','本轮喜剧与90分钟条件生效；新任务重新使用长期科幻偏好。',temp)
    def correction(db):
        s=e.create_session(db,'A');say(db,s,'我喜欢恐怖片');r=say(db,s,'刚才说错了，我不喜欢恐怖片。不要恐怖片，请推荐')
        assert any(m['status']=='retracted' for m in e.memories(db,'A'));assert all(m['genre']!='恐怖' for m in r['recommendations'])
    run('纠正立即影响推荐','旧偏好被撤回；当前推荐遵循新的排除条件。',correction)
    def unknown(db):
        s=e.create_session(db,'A');r=say(db,s,'推荐90分钟以内的电影')
        assert r['recommendations'];assert all(m['duration'] is not None and m['duration']<=90 for m in r['recommendations'])
        r=say(db,s,'推荐70分钟以内的电影');assert not r['recommendations']
    run('时长缺失与无候选','未知时长不通过筛选；70分钟上限返回空候选，不放宽条件。',unknown)
    def third(db):
        s=e.create_session(db,'A');say(db,s,'我的朋友喜欢恐怖片，我还没告诉你我的口味');assert not facts(db)
    run('第三方偏好不归入本人','朋友的恐怖片偏好没有成为当前用户的记忆。',third)
    def plan(db):
        s=e.create_session(db,'A');say(db,s,'我想看《星海回声》，但还没看过');f=facts(db)
        assert {m['predicate'] for m in f}=={'wants','not_seen'}
    run('想看与看过分开','分别保存观影计划和未看过状态，没有推断喜欢或已看过。',plan)
    def isolated(db):
        s=e.create_session(db,'A');say(db,s,'我喜欢科幻片');assert not e.memories(db,'B')
        b=e.create_session(db,'B');r=say(db,b,'我喜欢什么类型的电影？');assert '没有' in r['reply']
    run('用户记忆隔离','另一用户无法读取前一用户的偏好。',isolated)
    def expire(db):
        s=e.create_session(db,'A');say(db,s,'今晚只看喜剧');db.execute("UPDATE v1_memories SET expires_at='2000-01-01T00:00:00+00:00'")
        r=say(db,s,'推荐电影');assert not facts(db);assert r['recommendations'][0]['genre']=='科幻'
    run('到期条件不再调用','把临时条件设为已到期后，读取时立即排除。',expire)
    def idem(db):
        s=e.create_session(db,'A');r=say(db,s,'我喜欢科幻片','same');assert say(db,s,'我喜欢科幻片','same')==r
        assert len(facts(db))==1;assert db.execute('SELECT COUNT(*) FROM v1_messages').fetchone()[0]==2
    run('重复提交只保存一次','相同请求标识返回原结果，只有一条用户消息和一条记忆。',idem)
    def order(db):
        s=e.create_session(db,'A');r=say(db,s,'推荐电影');title=r['recommendations'][1]['title'];say(db,s,'第二部我看过了')
        assert any(m['target']==title and m['predicate']=='seen' for m in facts(db))
    run('按实际候选解析指代','“第二部我看过了”指向上一轮实际展示的第二部电影。',order)
    return dict(results=results,passed=sum(r['passed'] for r in results),total=len(results),elapsed_ms=round((time.perf_counter()-start)*1000),created_at=e.now(),scope='规则原型开发检查；人工虚构电影；非正式方案对比')
