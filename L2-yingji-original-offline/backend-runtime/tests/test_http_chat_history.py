"""HTTP chat/history with real temporary SQLite, movie catalog and offline mocks."""
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Event, Lock, Thread, get_ident
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from storage_memory.store import MemoryStore, MemoryStoreError
from strategy_recommendation.api.app import create_app
from strategy_recommendation.api.config import AppConfig
from strategy_recommendation.api.mock_dependencies import DependencyFactories, MockExtractor, MockRecommender
from strategy_recommendation.chat_turn import DependencyFailure
from strategy_recommendation.http_dto import ChatResponse
from strategy_recommendation.request_coordinator import ExecutionConfig, fingerprint_chat_request
from strategy_recommendation.snapshots import build_assistant_snapshot
from strategy_recommendation.user_guard import acquire_user_guard

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "data/movie_matching/redial_v33.db"
UNKNOWN = ("status", "recommendation_status", "usage_feedback_status", "write_status", "failed_steps")


class HTTPChatHistoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("http_test_movie_module", ROOT / "movie_matcher.py")
        cls.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.module)

    def setUp(self):
        self.temp = TemporaryDirectory(prefix="http_chat_history_")
        self.addCleanup(self.temp.cleanup)
        self.records = []
        self.record_lock = Lock()
        self.entered, self.release = Event(), Event()
        self.addCleanup(self.release.set)
        self.block_message = None
        self.extract_error = None
        self.reference_memory = False
        owner = self
        class Extractor(MockExtractor):
            def extract(self, *, message):
                with owner.record_lock:
                    owner.records.append(("extract", message))
                if message == owner.block_message:
                    owner.entered.set()
                    if not owner.release.wait(10):
                        raise RuntimeError("controlled test timeout")
                if owner.extract_error:
                    raise owner.extract_error
                return super().extract(message=message)
        class Recommender(MockRecommender):
            def generate(self, *, system_prompt, user_prompt):
                with owner.record_lock:
                    owner.records.append(("generate", None))
                result = super().generate(system_prompt=system_prompt, user_prompt=user_prompt)
                data = json.loads(user_prompt)
                if owner.reference_memory and data["memories"]:
                    result["recommendations"][0]["used_memory_ids"] = [data["memories"][0]["memory_id"]]
                return result
        dependencies = DependencyFactories("http-offline-fixtures-v1", Extractor, Recommender)
        self.dependencies = dependencies
        self.config = AppConfig(Path(self.temp.name) / "memory.db", CATALOG,
            ExecutionConfig(4, 31, 2, 10, dependencies.profile), ("http://127.0.0.1:8765",))
        self.app = create_app(self.config, movie_module=self.module, dependencies=dependencies)
        self.client = TestClient(self.app, raise_server_exceptions=False)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)
        self.runtime = self.app.state.runtime
        self.sid = self.backend(lambda r: r.store.start_session(7, "create-7"))
        self.request = dict(user_id=7, session_id=self.sid, request_id="chat-1", strategy="no", message=" 当前消息 ")

    def backend(self, operation):
        return self.runtime.run_sync(operation)

    def post(self, **changes):
        return self.client.post("/api/v1/chat", json=dict(self.request, **changes))

    def history(self, sid=None, user_id=7, **params):
        return self.client.get(f"/api/v1/sessions/{self.sid if sid is None else sid}/messages",
                               params=dict(user_id=user_id, **params))

    def counts(self):
        with self.record_lock:
            return (sum(name == "extract" for name, _ in self.records),
                    sum(name == "generate" for name, _ in self.records))

    def assert_error(self, response, status, code):
        self.assertEqual(response.status_code, status, response.text)
        self.assertEqual(set(response.json()), {"code", "message"})
        self.assertEqual(response.json()["code"], code)
        self.assertNotIn("SECRET", response.text)
        self.assertNotIn(self.temp.name, response.text)

    def state(self):
        def read(r):
            names = [row[0] for row in r.store.conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
            return {name: sorted((tuple(row) for row in r.store.conn.execute(
                'SELECT * FROM "' + name.replace('"', '""') + '"')), key=repr) for name in names}
        return self.backend(read)

    def register(self, request=None):
        request = self.request if request is None else request
        return self.backend(lambda r: r.store.begin_turn(request["user_id"], request["session_id"],
            request["request_id"], fingerprint_chat_request(request, self.config.execution)))

    def saved_request(self):
        return self.backend(lambda r: dict(r.store.conn.execute(
            "SELECT * FROM turn_requests WHERE user_id=7 AND request_id='chat-1'").fetchone()))

    def test_five_fields_real_mock_chat_returns_exact_twelve_fields_and_persists(self):
        response = self.post()
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(set(body), set(ChatResponse.__annotations__))
        self.assertEqual(body["status"], "success")
        self.assertEqual(body["recommendation_status"], "saved")
        self.assertEqual(body["write_status"]["assistant_message"], "confirmed")
        self.assertEqual(body["usage_feedback_status"], "skipped")
        self.assertTrue(body["recommendations"])
        self.assertTrue(all(set(c) == {"movie_id", "title", "year", "genres", "reason", "used_memory_ids"}
                            and "演示" in c["reason"] for c in body["recommendations"]))
        self.assertEqual(self.counts(), (1, 1))
        self.assertEqual(self.records[0], ("extract", self.request["message"]))
        self.assertEqual(json.loads(self.saved_request()["response"]), body)
        self.assertNotIn("memory_write_result", body)
        self.assertEqual(self.backend(lambda r: r.store.conn.execute("SELECT COUNT(*) FROM processed_turns").fetchone()[0]), 1)

    def test_three_strategies_switch_per_turn_without_outer_guard(self):
        for strategy in ("no", "all", "selective", "no"):
            response = self.post(strategy=strategy, request_id="turn-" + str(len(self.records)))
            self.assertEqual(response.status_code, 200, response.text)
            body = response.json()
            self.assertEqual(body["strategy"], strategy)
            self.assertEqual(body["used_memory_ids"], [])
            self.assertEqual(body["usage_feedback_status"], "skipped")
        self.assertEqual(self.counts(), (4, 4))

    def test_invalid_body_types_fields_and_values_have_no_business_side_effects(self):
        before = self.state()
        bodies = [None, [], "SECRET", {k:v for k,v in self.request.items() if k != "message"},
                  dict(self.request, turn_id=1), dict(self.request, candidate_limit=1),
                  dict(self.request, user_id=True), dict(self.request, session_id="1"),
                  dict(self.request, user_id=7.0), dict(self.request, message=False),
                  dict(self.request, message=" "), dict(self.request, request_id=""),
                  dict(self.request, strategy="No"), dict(self.request, request_id="x" * 129)]
        for body in bodies:
            with self.subTest(body=body):
                response = self.client.post("/api/v1/chat", json=body)
                self.assertEqual(response.status_code, 400, response.text)
                self.assertEqual(set(response.json()), {"code", "message"})
                self.assertNotIn("SECRET", response.text)
        self.assertEqual(self.state(), before)
        self.assertEqual(self.counts(), (0, 0))

    def test_malformed_json_is_safe_bad_request(self):
        response = self.client.post("/api/v1/chat", content="SECRET malformed JSON", headers={"Content-Type":"application/json"})
        self.assert_error(response, 400, "invalid_request")
        self.assertEqual(self.counts(), (0, 0))

    def test_completed_replay_is_original_response_no_search_extraction_or_generation(self):
        first = self.post()
        before = self.state()
        with patch.object(self.runtime._movies, "search_movies", side_effect=AssertionError("no repeat search")):
            second = self.post()
        self.assertEqual(second.status_code, 200)
        self.assertEqual(second.json(), first.json())
        self.assertEqual(self.counts(), (1, 1))
        self.assertEqual(self.state(), before)

    def test_same_request_id_different_payload_conflict(self):
        self.post()
        before = self.state()
        self.assert_error(self.post(message="SECRET different message"), 409, "request_conflict")
        self.assert_error(self.post(strategy="all"), 409, "request_conflict")
        self.assertEqual(self.counts(), (1, 1))
        self.assertEqual(self.state(), before)

    def test_in_progress_does_not_execute(self):
        self.register()
        self.assert_error(self.post(), 409, "request_in_progress")
        self.assertEqual(self.counts(), (0, 0))
        self.assertEqual(self.saved_request()["status"], "in_progress")

    def test_needs_recovery_does_not_execute_or_auto_recover(self):
        begin = self.register()
        def prepare(r):
            r.store.append_message(7, self.sid, begin["turn_id"], "assistant", "saved earlier",
                meta=build_assistant_snapshot("no", []))
            return r.store.fail_turn(7, self.sid, "chat-1", begin["attempt"], "controlled_failure", retryable=False)
        self.assertEqual(self.backend(prepare)["status"], "needs_recovery")
        before = self.state()
        self.assert_error(self.post(), 409, "request_needs_recovery")
        self.assertEqual(self.counts(), (0, 0))
        self.assertEqual(self.state(), before)

    def test_retry_is_conservatively_finalized_without_business_execution(self):
        begin = self.register()
        self.backend(lambda r: r.store.fail_turn(7, self.sid, "chat-1", begin["attempt"], "controlled", retryable=True))
        self.assert_error(self.post(), 409, "retry_disabled")
        row = self.saved_request()
        self.assertEqual((row["status"], row["attempt"], row["error_code"]), ("failed", 2, "retry_disabled"))
        self.assertEqual(self.counts(), (0, 0))

    def test_registration_unknown_after_commit_can_replay_without_rerunning(self):
        complete = MemoryStore.complete_turn
        attempts = []
        def lost(store, *args, **kwargs):
            attempts.append(1)
            complete(store, *args, **kwargs)
            raise sqlite3.OperationalError("SECRET lost response acknowledgment")
        with patch.object(MemoryStore, "complete_turn", new=lost):
            self.assert_error(self.post(), 503, "registration_unknown")
        self.assertEqual(attempts, [1])
        row = self.saved_request()
        self.assertEqual(row["status"], "completed")
        response = self.post()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), json.loads(row["response"]))
        self.assertEqual(self.counts(), (1, 1))

    def test_stale_attempt_keeps_unknown_registration_without_fail_overwrite(self):
        complete = MemoryStore.complete_turn
        def stale(store, user_id, sid, request_id, attempt, response):
            return complete(store, user_id, sid, request_id, attempt+1, response)
        with patch.object(MemoryStore, "complete_turn", new=stale),                 patch.object(MemoryStore, "fail_turn", side_effect=AssertionError("must not fail completed-unknown work")):
            self.assert_error(self.post(), 409, "stale_attempt")
        self.assertEqual(self.saved_request()["status"], "in_progress")
        self.assertEqual(self.counts(), (1, 1))

    def test_invalid_stored_response_not_returned_or_replaced(self):
        begin = self.register()
        def prepare(r):
            r.store.append_message(7, self.sid, begin["turn_id"], "assistant", "saved earlier")
            r.store.complete_turn(7, self.sid, "chat-1", begin["attempt"], {"SECRET":"not a chat DTO"})
        self.backend(prepare)
        self.assert_error(self.post(), 500, "invalid_stored_response")
        self.assertEqual(self.counts(), (0, 0))

    def test_feedback_partial_success_preserves_saved_response_and_unknown(self):
        def seed(r):
            r.store.apply_candidates(7, self.sid, 1, {"status":"ok", "source_text":"喜欢喜剧",
                "candidates":[{"intent":"assert","about":"self","layer":"short","type":"genre",
                    "value":"comedy","seen":"unknown","sentiment":"like","strength":"medium","evidence":"喜欢喜剧"}]})
            return r.store.get_all_memories(7, self.sid)[0]["memory_id"]
        mid = self.backend(seed)
        self.reference_memory = True
        with patch.object(MemoryStore, "mark_used", side_effect=MemoryStoreError("memory_not_found", "SECRET")) as usage:
            response = self.post(strategy="all")
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual((body["status"], body["recommendation_status"], body["usage_feedback_status"]),
                         ("partial_success", "saved", "unknown"))
        self.assertEqual(body["write_status"]["assistant_message"], "confirmed")
        self.assertEqual(body["write_status"]["memory_usage"], "unknown")
        self.assertEqual(body["used_memory_ids"], [mid])
        self.assertEqual(body["failed_steps"], [{"step":"memory_usage","code":"memory_not_found"}])
        self.assertTrue(body["reply"] and body["recommendations"])
        usage.assert_called_once_with(7, [mid])
        self.assertEqual(self.post(strategy="all").json(), body)
        historical = self.history().json()["messages"][-1]
        self.assertTrue(all(historical[field] is None for field in UNKNOWN))
        self.assertEqual(historical["recommendations"], body["recommendations"])
        self.assertEqual(self.counts(), (1, 1))

    def test_assistant_commit_lost_ack_returns_recovery_error_without_retry(self):
        append = MemoryStore.append_message
        attempts = []
        def lost(store, user_id, sid, turn_id, role, text, meta=None):
            attempts.append(role)
            result = append(store,user_id,sid,turn_id,role,text,meta)
            if role == "assistant":
                raise sqlite3.OperationalError("SECRET lost assistant acknowledgment")
            return result
        with patch.object(MemoryStore, "append_message", new=lost):
            self.assert_error(self.post(), 409, "request_needs_recovery")
        self.assertEqual(attempts, ["user", "assistant"])
        self.assertEqual(self.saved_request()["status"], "needs_recovery")
        self.assertEqual(len(self.history().json()["messages"]), 2)
        self.assertEqual(self.counts(), (1, 1))

    def test_extraction_failure_then_failure_registration_error_is_unknown(self):
        self.extract_error = DependencyFailure("SECRET extraction failure")
        with patch.object(MemoryStore, "fail_turn", side_effect=sqlite3.OperationalError("SECRET")) as fail:
            self.assert_error(self.post(), 503, "registration_unknown")
        self.assertEqual(fail.call_count, 1)
        self.assertEqual(self.counts(), (1, 0))
        self.assertEqual(self.saved_request()["status"], "in_progress")

    def test_connections_close_on_dependency_error_in_the_execution_thread(self):
        from strategy_recommendation.api import runtime as runtime_module
        real_connect = runtime_module.connect
        connections = []
        class Tracked:
            def __init__(self, conn):
                self.conn, self.owner, self.closed = conn, get_ident(), False
            def __getattr__(self, key):
                return getattr(self.conn,key)
            def close(self):
                self.close_thread = get_ident()
                self.conn.close()
                self.closed = True
        def connect(*args):
            proxy = Tracked(real_connect(*args)); connections.append(proxy); return proxy
        self.extract_error = DependencyFailure("SECRET")
        with patch.object(runtime_module, "connect", side_effect=connect):
            self.assert_error(self.post(), 500, "chat_turn_failed")
        self.assertEqual(len(connections), 1)
        self.assertTrue(connections[0].closed)
        self.assertEqual(connections[0].owner, connections[0].close_thread)
        self.assertEqual(self.counts(), (1, 0))

    def test_external_shared_guard_blocks_http_before_registration(self):
        with acquire_user_guard(7):
            self.assert_error(self.post(), 409, "user_busy")
        self.assertEqual(self.counts(), (0, 0))
        self.assertEqual(self.backend(lambda r: r.store.conn.execute("SELECT COUNT(*) FROM turn_requests").fetchone()[0]), 0)
        self.assertEqual(self.post().status_code, 200)

    def test_same_user_different_session_concurrent_request_is_busy(self):
        sid2 = self.backend(lambda r: r.store.start_session(7,"create-7-second"))
        self.block_message = "block-first"
        responses = []
        worker = Thread(target=lambda: responses.append(self.post(message="block-first")))
        worker.start()
        try:
            self.assertTrue(self.entered.wait(5))
            self.assert_error(self.post(session_id=sid2,request_id="other"),409,"user_busy")
        finally:
            self.release.set();worker.join(10)
        self.assertFalse(worker.is_alive())
        self.assertEqual(responses[0].status_code,200,responses[0].text)
        self.assertEqual(self.counts(),(1,1))

    def test_different_user_can_complete_while_first_user_is_blocked(self):
        sid8 = self.backend(lambda r: r.store.start_session(8,"create-8"))
        self.block_message = "block-first"
        responses = []
        worker = Thread(target=lambda: responses.append(self.post(message="block-first")))
        worker.start()
        try:
            self.assertTrue(self.entered.wait(5))
            peer = self.post(user_id=8,session_id=sid8,request_id="user8",message="other")
            self.assertEqual(peer.status_code,200,peer.text)
            self.assertTrue(worker.is_alive())
        finally:
            self.release.set();worker.join(10)
        self.assertFalse(worker.is_alive())
        self.assertEqual(responses[0].status_code,200)
        self.assertEqual(self.counts(),(2,2))

    def test_history_restores_saved_reply_cards_and_null_states_without_dependencies(self):
        chat = self.post().json()
        before = self.counts()
        with patch.object(self.runtime._movies,"search_movies",side_effect=AssertionError("no history search")),                 patch.object(self.runtime._movies,"get_movie",side_effect=AssertionError("no history detail")),                 patch.object(self.runtime._movies,"get_movies_by_ids",side_effect=AssertionError("no history batch")):
            response = self.history()
        self.assertEqual(response.status_code,200,response.text)
        messages=response.json()["messages"]
        self.assertEqual([m["role"] for m in messages],["user","assistant"])
        self.assertEqual(messages[0]["text"],self.request["message"])
        self.assertEqual(messages[1]["text"],chat["reply"])
        self.assertEqual(messages[1]["recommendations"],chat["recommendations"])
        self.assertEqual(messages[1]["strategy"],chat["strategy"])
        self.assertEqual(messages[1]["turn_id"],chat["turn_id"])
        self.assertEqual(messages[1]["snapshot_status"],"complete")
        for m in messages:
            self.assertTrue(all(m[field] is None for field in UNKNOWN))
            self.assertNotIn("meta",m)
        self.assertEqual(self.counts(),before)

    def test_legacy_missing_invalid_and_unsupported_snapshots_do_not_fabricate_cards(self):
        fixtures=[({'strategy':'selective','recommendations':[{'movie_id':42,'reason':'旧理由','used_memory_ids':[7]}]},'legacy'),
                  (None,'missing'),({'snapshot_version':1,'strategy':'no','recommendations':[{}]},'invalid'),
                  ({'snapshot_version':2,'strategy':'no','recommendations':[]},'unsupported')]
        for turn,(meta,_) in enumerate(fixtures,1):
            self.backend(lambda r,turn=turn,meta=meta: r.store.append_message(7,self.sid,turn,'assistant','原回复',meta))
        response=self.history()
        self.assertEqual(response.status_code,200,response.text)
        messages=response.json()['messages']
        self.assertEqual([m['snapshot_status'] for m in messages],[state for _,state in fixtures])
        self.assertEqual(set(messages[0]['recommendations'][0]),{'movie_id','reason','used_memory_ids'})
        self.assertTrue(all(m['recommendations'] is None for m in messages[1:]))
        self.assertTrue(all(m['status'] is None for m in messages))
        self.assertEqual(self.counts(),(0,0))

    def test_history_preserves_custom_card_order_unicode_nullable_and_empty_genres(self):
        cards=[{'movie_id':42,'title':'电影乙','year':None,'genres':[],'reason':'理由乙','used_memory_ids':[]},
               {'movie_id':1,'title':'电影甲','year':1995,'genres':['Comedy'],'reason':'理由甲','used_memory_ids':[]}]
        self.backend(lambda r:r.store.append_message(7,self.sid,1,'assistant','原始回复',build_assistant_snapshot('no',cards)))
        message=self.history().json()['messages'][0]
        self.assertEqual(message['recommendations'],cards)
        self.assertEqual(message['text'],'原始回复')
        self.assertEqual(self.counts(),(0,0))

    def test_empty_v1_recommendations_are_complete(self):
        self.backend(lambda r:r.store.append_message(7,self.sid,1,'assistant','没有推荐',build_assistant_snapshot('no',[])))
        message=self.history().json()['messages'][0]
        self.assertEqual((message['snapshot_status'],message['recommendations']),('complete',[]))
        self.assertTrue(all(message[field] is None for field in UNKNOWN))

    def test_ended_session_history_read_and_new_chat_rejected(self):
        self.post()
        self.backend(lambda r:r.store.end_session(7,self.sid))
        self.assertEqual(self.history().status_code,200)
        self.assertEqual(len(self.history().json()['messages']),2)
        self.assert_error(self.post(request_id='new-after-end'),409,'session_ended')
        self.assertEqual(self.post().status_code,200)  # Completed response is still accessible.
        self.assertEqual(self.counts(),(1,1))

    def test_cross_user_chat_and_history_are_not_found(self):
        self.post()
        self.backend(lambda r:r.store.start_session(8,'create-8'))
        self.assert_error(self.history(user_id=8),404,'session_not_found')
        self.assert_error(self.post(user_id=8,request_id='user8'),404,'session_not_found')
        self.assertEqual(self.counts(),(1,1))

    def test_history_last_n_means_rounds_not_messages(self):
        for turn in range(1,4):
            self.backend(lambda r,turn=turn:r.store.append_message(7,self.sid,turn,'user','用户'+str(turn)))
            self.backend(lambda r,turn=turn:r.store.append_message(7,self.sid,turn,'assistant','助手'+str(turn),build_assistant_snapshot('no',[])))
        messages=self.history(last_n=2).json()['messages']
        self.assertEqual([m['turn_id'] for m in messages],[2,2,3,3])
        self.assertEqual([m['role'] for m in messages],['user','assistant','user','assistant'])

    def test_history_invalid_params_are_rejected_before_connection(self):
        paths=[f'/api/v1/sessions/{self.sid}/messages', '/api/v1/sessions/true/messages?user_id=7',
            '/api/v1/sessions/0/messages?user_id=7', f'/api/v1/sessions/{self.sid}/messages?user_id=true',
            f'/api/v1/sessions/{self.sid}/messages?user_id=7&last_n=0',
            f'/api/v1/sessions/{self.sid}/messages?user_id=7&last_n=1.5',
            f'/api/v1/sessions/{self.sid}/messages?user_id=7&extra=x',
            f'/api/v1/sessions/{self.sid}/messages?user_id=7&user_id=8']
        from strategy_recommendation.api import runtime as runtime_module
        with patch.object(runtime_module,'connect',side_effect=AssertionError('invalid params should not connect')) as connect:
            for path in paths:
                with self.subTest(path=path):
                    response=self.client.get(path)
                    self.assertEqual(response.status_code,400,response.text)
            connect.assert_not_called()

    def test_cors_preflight_and_mock_health(self):
        response=self.client.options('/api/v1/chat',headers={'Origin':'http://127.0.0.1:8765',
            'Access-Control-Request-Method':'POST','Access-Control-Request-Headers':'Content-Type'})
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.headers['access-control-allow-origin'],'http://127.0.0.1:8765')
        self.assertNotIn('access-control-allow-credentials',response.headers)
        self.assertEqual(self.client.get('/api/v1/health').json(),{'status':'ok','dependency_mode':'mock'})
        self.assertEqual(self.counts(),(0,0))

    def test_business_routes_before_lifespan_are_unavailable(self):
        app = create_app(self.config, movie_module=self.module, dependencies=self.dependencies)
        # Deliberately do not enter lifespan; no connection may be opened.
        client = TestClient(app, raise_server_exceptions=False)
        try:
            self.assert_error(client.post('/api/v1/chat',json=self.request),503,'service_unavailable')
            self.assert_error(client.get(f'/api/v1/sessions/{self.sid}/messages?user_id=7'),503,'service_unavailable')
        finally:
            client.close()

    def test_non_json_database_meta_is_safe_server_error_not_fabricated_history(self):
        self.backend(lambda r:r.store.append_message(7,self.sid,1,'assistant','real message'))
        self.backend(lambda r:r.store.conn.execute("UPDATE messages SET meta=? WHERE session_id=?",('SECRET invalid JSON',self.sid)))
        self.assert_error(self.history(),500,'internal_error')
        self.assertEqual(self.counts(),(0,0))

    def test_fresh_application_reads_same_persistent_history_without_generation(self):
        response = self.post().json()
        peer = create_app(self.config,movie_module=self.module,dependencies=self.dependencies)
        with TestClient(peer) as client:
            history = client.get(f'/api/v1/sessions/{self.sid}/messages?user_id=7')
            self.assertEqual(history.status_code,200,history.text)
            self.assertEqual(history.json()['messages'][-1]['recommendations'],response['recommendations'])
            self.assertEqual(history.json()['messages'][-1]['text'],response['reply'])
        self.assertEqual(self.counts(),(1,1))
