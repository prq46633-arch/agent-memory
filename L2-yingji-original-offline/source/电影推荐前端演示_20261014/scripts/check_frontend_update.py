"""Integration checks for text extraction and viewing status changes, using a disposable DB."""
import sys
import tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient
from app import main

passed=[]
def check(name,value):
    assert value,name
    passed.append(name)

with tempfile.TemporaryDirectory() as folder:
    main.DB_PATH=Path(folder)/'test.db'
    with TestClient(main.app) as c:
        sid=c.post('/api/v1/demo/sessions',json={}).json()['id']
        url='/api/v1/demo/memories'
        text='我喜欢科幻片，想看《星海回声》，今晚只看90分钟以内的电影。'
        facts=c.post(url+'/extract',json={'session_id':sid,'content':text}).json()['facts']
        check('extract preference, plan and duration',len(facts)==3)
        check('preview never writes memories',not c.get('/api/v1/demo/state').json()['memories'])
        check('unknown text has no facts',not c.post(url+'/extract',json={'session_id':sid,'content':'你好'}).json()['facts'])
        check('other user cannot preview this session',c.post('/api/v1/guest/memories/extract',json={'session_id':sid,'content':text}).status_code==404)
        invalid=[facts[0],dict(kind='plan',target='不存在的电影',predicate='wants')]
        check('batch rejects invalid fact',c.post(url+'/batch',json={'session_id':sid,'source':text,'facts':invalid}).status_code==422)
        check('failed batch writes nothing',not c.get('/api/v1/demo/state').json()['memories'])
        check('changed input rejected',c.post(url+'/batch',json={'session_id':sid,'source':'我喜欢动画','facts':facts}).status_code==422)
        check('save selected facts',c.post(url+'/batch',json={'session_id':sid,'source':text,'facts':facts[:2]}).status_code==200)
        memories=c.get('/api/v1/demo/state').json()['memories']
        check('only selected facts saved',len(memories)==2 and all(m['kind']!='temporary' for m in memories))
        check('original text saved as source',all(m['source']==text for m in memories))
        plan=next(m for m in memories if m['kind']=='plan')
        result=c.put(url+'/'+plan['id'],json={'session_id':sid,'kind':'watched','target':'星海回声','predicate':'seen'})
        check('plan can become watched',result.status_code==200)
        memories=c.get('/api/v1/demo/state').json()['memories']
        check('old plan withdrawn',next(m for m in memories if m['id']==plan['id'])['status']=='retracted')
        watched=result.json()['id']
        check('watched can become plan',c.put(url+'/'+watched,json={'session_id':sid,'kind':'plan','target':'星海回声','predicate':'wants'}).status_code==200)
        html=c.get('/').text
        check('library entry present and timeline removed','data-page="library"' in html and '变化记录' not in html)
        check('removed banner absent','你的每一次表达，都有迹可循' not in html)
        js=c.get('/static/app.js').text
        check('timeline rendering removed','timelineView' not in js)

print(f'Frontend update integration: {len(passed)}/{len(passed)} passed')
for name in passed: print('PASS '+name)
