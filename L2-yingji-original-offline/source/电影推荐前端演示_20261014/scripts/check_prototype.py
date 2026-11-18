"""API and restart persistence checks using a disposable SQLite file."""
import json
import sys
import tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient
from app import main
from app.checks import run_checks
results=[]
def check(name,condition):
    if not condition: raise AssertionError(name)
    results.append(name)
with tempfile.TemporaryDirectory() as folder:
    main.DB_PATH=Path(folder)/'test.db'
    with TestClient(main.app) as c:
        s=c.post('/api/v1/demo/sessions',json={}).json()['id']
        route=f'/api/v1/demo/sessions/{s}/messages'
        body={'content':'我喜欢科幻片，推荐电影','request_id':'test-request'}
        r=c.post(route,json=body);check('chat and recommendation',r.status_code==200 and r.json()['recommendations'][0]['genre']=='科幻')
        state=c.get('/api/v1/demo/state').json();mid=state['memories'][0]['id']
        check('cross-user memory edit blocked',c.patch(f'/api/v1/guest/memories/{mid}',json={'status':'paused'}).status_code==404)
        check('cross-user session blocked',c.get(f'/api/v1/guest/sessions/{s}').status_code==404)
        check('pause memory',c.patch(f'/api/v1/demo/memories/{mid}',json={'status':'paused'}).status_code==200)
        paused=c.post(route,json={'content':'推荐电影','request_id':'paused'}).json();check('paused memory excluded',mid not in paused['used_memory_ids'])
        check('resume memory',c.patch(f'/api/v1/demo/memories/{mid}',json={'status':'active'}).status_code==200)
        check('delete memory',c.delete(f'/api/v1/demo/memories/{mid}').status_code==200)
        check('deleted memory removed',not c.get('/api/v1/demo/state').json()['memories'])
        retry=c.post(route,json=body).json();check('retry does not restore deleted memory',not retry['used_memory_ids'] and not c.get('/api/v1/demo/state').json()['memories'])
        history=c.get(f'/api/v1/demo/sessions/{s}').json()['messages'];check('derived evidence scrubbed',all(mid not in str(m['payload']) for m in history))
        manual=c.post('/api/v1/demo/memories',json={'session_id':s,'kind':'preference','target':'动画','predicate':'likes'});check('manual memory creation',manual.status_code==200)
        mid2=manual.json()['id']
        edited=c.put(f'/api/v1/demo/memories/{mid2}',json={'session_id':s,'kind':'preference','target':'动画','predicate':'dislikes'});check('manual correction',edited.status_code==200)
        check('empty message rejected',c.post(route,json={'content':'  ','request_id':'blank'}).status_code==422)
        check('bad memory fields rejected',c.post('/api/v1/demo/memories',json={'session_id':s,'kind':'plan','target':'科幻','predicate':'seen'}).status_code==422)
    with TestClient(main.app) as restarted:
        check('persisted across application restart',any(m['target']=='动画' and m['predicate']=='dislikes' and m['status']=='active' for m in restarted.get('/api/v1/demo/state').json()['memories']))
report={'api_checks':results,'api_passed':len(results),'engine':run_checks()}
output=Path(__file__).resolve().parents[1]/'docs'/'prototype-check-results.json'
output.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
print(f'API: {len(results)} passed; engine: {report["engine"]["passed"]}/{report["engine"]["total"]}; report: docs/prototype-check-results.json')
