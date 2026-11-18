"""100 fixed synthetic semantic cases and 30 transactional state sequences."""
import json
from pathlib import Path
import sys
import unittest
from datetime import datetime,timedelta,timezone

PROJECT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(PROJECT/'local-real/backend-runtime/src'),str(PROJECT/'scripts')]
from storage_memory.db import open_db
from backend4_semantics import EvidenceMemoryStore,initialize_semantics,normalize_extraction,hard_negative_ids

DATA=json.loads((PROJECT/'scripts/fixtures/optimization_baseline.json').read_text(encoding='utf-8'))


class FixedBaseline(unittest.TestCase):
    def test_one_hundred_labeled_single_turn_cases(self):
        self.assertEqual(len(DATA['single_turn']),100)
        for item in DATA['single_turn']:
            with self.subTest(case=item['id']):
                result=normalize_extraction({'status':'ok','source_text':item['message'],
                    'candidates':[item['input']],'current_request':{}},item['message'])
                if item['expected'] is None:
                    self.assertEqual(result['candidates'],[])
                else:
                    self.assertEqual(len(result['candidates']),1)
                    self.assertEqual({k:result['candidates'][0][k] for k in item['expected']},item['expected'])

    def test_thirty_multiturn_state_sequences(self):
        self.assertEqual(len(DATA['sequences']),30)
        for item in DATA['sequences']:
            with self.subTest(case=item['id']):
                conn=open_db(':memory:')
                try:
                    initialize_semantics(conn)
                    clock=[datetime(2026,1,1,tzinfo=timezone.utc)]
                    store=EvidenceMemoryStore(conn,clock=lambda:clock[0].strftime('%Y-%m-%dT%H:%M:%SZ'))
                    sid=store.start_session(1,'initial');turn=0
                    who='我' if item['about']=='self' else '我的伴侣'
                    def apply(message):
                        nonlocal turn
                        turn+=1
                        payload=normalize_extraction({'status':'ok','source_text':message,'current_request':{},'candidates':[
                            {'intent':'assert','about':'self','layer':'long','type':'genre','value':item['genre'],
                             'seen':'unknown','sentiment':'like','strength':'strong','evidence':message}]},message)
                        return store.apply_candidates(1,sid,turn,payload)
                    if item['kind']=='temporary_expiry':
                        apply(who+'今天不想看'+item['label']+'电影。')
                        store.end_session(1,sid);sid=store.start_session(1,'next')
                        self.assertEqual(store.get_all_memories(1,sid),[])
                        self.assertEqual(conn.execute("SELECT count(*) FROM memories WHERE layer='long'").fetchone()[0],0)
                    elif item['kind']=='dislike_reversal':
                        apply(who+'长期喜欢'+item['label']+'电影。')
                        apply(who+'不喜欢'+item['label']+'电影。')
                        memory=store.get_all_memories(1,sid)[0]
                        self.assertEqual((memory['about'],memory['sentiment']),(item['about'],'dislike'))
                        self.assertIsNotNone(conn.execute('SELECT supersedes_id FROM app_memory_evidence ORDER BY evidence_id DESC LIMIT 1').fetchone()[0])
                    else:
                        apply(who+'绝不看'+item['label']+'电影。')
                        mid=store.get_all_memories(1,sid)[0]['memory_id']
                        for n in range(8):
                            store.end_session(1,sid)
                            clock[0]+=timedelta(minutes=1)
                            sid=store.start_session(1,'decay-'+str(n))
                        self.assertLess(store.get_all_memories(1,sid)[0]['confidence'],.6)
                        self.assertIn(mid,hard_negative_ids(store,1))
                        apply(who+'现在长期喜欢'+item['label']+'电影。')
                        self.assertNotIn(mid,hard_negative_ids(store,1))
                finally:conn.close()


if __name__=='__main__':unittest.main()
