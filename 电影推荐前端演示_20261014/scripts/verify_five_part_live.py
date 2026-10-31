"""Synthetic real-service acceptance, durable intents and no failed-turn replay."""
from datetime import datetime,timezone
import json
from pathlib import Path
import urllib.error
import urllib.request
import uuid
import sys

PROJECT=Path(__file__).resolve().parents[1]
OUT=PROJECT/'outputs/five_part_20261031/live.json'
if len(sys.argv)>1:OUT=Path(sys.argv[1]).resolve()
ORIGIN='http://127.0.0.1:8002/api/v1'


def call(path,body=None):
    request=urllib.request.Request(ORIGIN+path,data=None if body is None else json.dumps(body,ensure_ascii=False).encode('utf-8'),
        headers={'Content-Type':'application/json'},method='GET' if body is None else 'POST')
    with urllib.request.urlopen(request,timeout=480 if path=='/chat' else 20) as response:
        return json.load(response)


def main():
    if OUT.exists():raise RuntimeError('existing_verification_do_not_replay')
    assert call('/health')=={'status':'ok','dependency_mode':'real'}
    uid=int(datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S'))
    try:call('/sessions?user_id='+str(uid))
    except urllib.error.HTTPError as error:assert error.code==404
    else:raise RuntimeError('diagnostic_user_already_exists')
    state={'status':'running','synthetic_only':True,'user_id':uid,'operations':[],'checks':[]}
    OUT.parent.mkdir(parents=True,exist_ok=True);OUT.touch(exist_ok=False)
    def save():OUT.write_text(json.dumps(state,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    def write(path,body):
        operation={'path':path,'body':body,'status':'pending'}
        state['operations'].append(operation);save()
        result=call(path,body);operation.update(status='confirmed',response=result);save();return result
    def check(name):
        state['checks'].append(name);save();print(json.dumps({'check':name,'status':'passed'}),flush=True)
    try:
        write(f'/users/{uid}/memories',{'request_id':uuid.uuid4().hex,'source_text':
            'Synthetic: I like comedy; my partner likes science fiction; never recommend horror; I watched Toy Story (1995).',
            'candidates':[
                {'about':'self','layer':'long','type':'genre','value':'comedy','sentiment':'like','strength':'strong'},
                {'about':'partner','layer':'long','type':'genre','value':'sci-fi','sentiment':'like','strength':'strong'},
                {'about':'self','layer':'long','type':'genre','value':'horror','sentiment':'dislike','strength':'strong'},
                {'about':'self','layer':'event','type':'movie','value':'Toy Story','movie_title':'Toy Story','movie_year':1995,'seen':'yes','sentiment':'neutral','strength':'strong'}]})
        sid=write('/sessions',{'user_id':uid,'request_id':uuid.uuid4().hex})['session_id']
        previous=set()
        for message,strategy in [
            ('只要同时包含喜剧和科幻类型，给我和伴侣推荐两部电影。','selective'),
            ('不要重看，仍然只要同时包含喜剧和科幻类型，给我和伴侣推荐两部新电影。','selective'),
            ('只要恐怖片，给我自己推荐一部电影。','no')]:
            body={'user_id':uid,'session_id':sid,'request_id':uuid.uuid4().hex,'strategy':strategy,'message':message}
            result=write('/chat',body)
            cards=result['recommendations'];assert result['status']=='success' and len(cards)==(1 if strategy=='no' else 2),'expected_valid_cards'
            if strategy!='no':
                assert all({'comedy','sci-fi'}<={g.casefold() for g in c['genres']} and 'horror' not in {g.casefold() for g in c['genres']} for c in cards),'hard_conditions'
                assert not previous.intersection(c['movie_id'] for c in cards),'negated_rewatch_repeat'
                previous.update(c['movie_id'] for c in cards)
            else:assert all('horror' in {g.casefold() for g in c['genres']} for c in cards),'no_memory_boundary'
            status=call(f'/users/{uid}/requests/{body["request_id"]}?session_id={sid}')
            assert status['status']=='completed' and status['response']==result,'exact_original_receipt'
            assert not status['automatic_retry_allowed']
            names={s['stage'] for s in status['stages'] if s['status']=='confirmed'}
            assert {'registration','extraction','intent','memory_write','recall','selection','validation','reply','assistant_message','receipt'}<=names,'stage_trace'
            state.setdefault('stage_samples',[]).append({'strategy':strategy,'duration_ms':status['duration_ms'],'stages':status['stages']});save()
            check('joint_conditions_and_novelty' if strategy!='no' else 'no_memory_current_only')
        preserved=call(f'/users/{uid}/memories')['memories']
        assert any(m['type']=='genre' and m['value']=='horror' and m['about']=='self' and m['layer']=='long' and m['sentiment']=='dislike' for m in preserved),'long_term_dislike_overwritten_by_current_requirement'
        check('current_requirement_preserves_long_term_dislike')
        correction=write('/chat',{'user_id':uid,'session_id':sid,'request_id':uuid.uuid4().hex,
            'strategy':'all','message':'我没看过《Toy Story》，是伴侣看过。'})
        assert not correction['recommendations']
        facts=call(f'/users/{uid}/memory-facts?session_id={sid}')
        records=call(f'/users/{uid}/memories')['memories']
        viewed=[m for m in records if m['type']=='movie' and m.get('movie_title')=='Toy Story']
        assert {m['about']:m['seen'] for m in viewed}=={'self':'no','partner':'yes'},'subject_correction'
        assert any(f['evidence'] and f['evidence']['correction'] for f in facts['facts'] if f['about']=='self'),'correction_evidence'
        check('subject_correction_and_effective_facts')
        state['status']='passed';save();print(json.dumps({'status':'passed','synthetic_turns':4,'user_id':uid}),flush=True)
    except Exception as error:
        state.update(status='failed',error_type=type(error).__name__);save();raise


if __name__=='__main__':main()
