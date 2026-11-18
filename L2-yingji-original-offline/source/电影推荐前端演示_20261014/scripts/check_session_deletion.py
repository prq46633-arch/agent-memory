"""Session deletion checks; all data lives in a temporary database."""
import sys
import tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient
from app import main

checks=[]
def check(name,value):
    assert value,name
    checks.append(name)

with tempfile.TemporaryDirectory() as folder:
    main.DB_PATH=Path(folder)/'sessions.db'
    with TestClient(main.app) as c:
        first=c.post('/api/v1/demo/sessions',json={}).json()
        sid=first['id'];route=f'/api/v1/demo/sessions/{sid}'
        c.post(route+'/messages',json={'content':'我喜欢科幻片，想看《星海回声》，今晚只看喜剧','request_id':'first'})
        shared=c.post('/api/v1/demo/sessions',json={'continue_session_id':sid}).json()
        other=c.post('/api/v1/demo/sessions',json={}).json()
        guest=c.post('/api/v1/guest/sessions',json={}).json()
        check('cross-user deletion rejected',c.delete(f'/api/v1/guest/sessions/{sid}').status_code==404)
        check('owner session survives rejected deletion',c.get(route).status_code==200)
        check('delete session',c.delete(route).status_code==200)
        check('deleted session inaccessible',c.get(route).status_code==404)
        check('deleted session cannot receive messages',c.post(route+'/messages',json={'content':'推荐电影','request_id':'again'}).status_code==404)
        state=c.get('/api/v1/demo/state').json()
        check('deleted session removed from list',sid not in [s['id'] for s in state['sessions']])
        check('other session remains',other['id'] in [s['id'] for s in state['sessions']])
        check('saved long-term preference retained',any(m['kind']=='preference' and m['status']=='active' for m in state['memories']))
        check('saved watch plan retained',any(m['kind']=='plan' and m['status']=='active' for m in state['memories']))
        check('shared temporary conditions retained',any(m['kind']=='temporary' and m['status']=='active' for m in state['memories']))
        with main.connection() as db:
            check('messages removed from database',db.execute('SELECT COUNT(*) FROM v1_messages WHERE session_id=?',(sid,)).fetchone()[0]==0)
        check('source links cleared while source text retained',all(m['source_id'] is None and m['source'] for m in state['memories']))
        check('delete final session for shared task',c.delete(f'/api/v1/demo/sessions/{shared["id"]}').status_code==200)
        state=c.get('/api/v1/demo/state').json()
        check('orphan temporary conditions expire',all(m['status']=='expired' for m in state['memories'] if m['kind']=='temporary'))
        check('other user remains intact',c.get(f'/api/v1/guest/sessions/{guest["id"]}').status_code==200)
        check('repeat deletion gives 404',c.delete(route).status_code==404)
        check('delete last session',c.delete(f'/api/v1/demo/sessions/{other["id"]}').status_code==200 and not c.get('/api/v1/demo/state').json()['sessions'])
        check('can start again after deleting last session',c.post('/api/v1/demo/sessions',json={}).status_code==200)
        js=c.get('/static/app.js').text
        check('all four marked captions removed',all(t not in js for t in ['只记录明确表达 · 可随时管理记忆','Enter 发送 / Shift+Enter 换行','12 部虚构影片，仅用于功能演示 · 已确认看过的影片会被排除','临时条件仅用于所属任务，于北京时间午夜到期。']))
    with TestClient(main.app) as c:
        check('deletion persists across restart',c.get(route).status_code==404)

print(f'Session deletion: {len(checks)}/{len(checks)} passed')
for name in checks: print('PASS '+name)
