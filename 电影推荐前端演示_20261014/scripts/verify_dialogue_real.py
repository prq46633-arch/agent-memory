"""Isolated real-model HTTP verification; never opens the user's memory database."""
from datetime import datetime, timezone
from dataclasses import replace
import json
import os
from pathlib import Path
import sys
import time
import uuid
from unittest.mock import patch

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT/'scripts'))
import run_backend4_real as launcher


def main():
    label = sys.argv[1] if len(sys.argv) > 1 else 'isolated'
    if not label.isascii() or not label.replace('-', '').isalnum():
        raise ValueError('invalid_run_label')
    output = PROJECT/'outputs/dialogue_20261030'/label
    output.mkdir(parents=True, exist_ok=True)
    results_path = output/'isolated-real-results.json'
    if results_path.exists():
        raise RuntimeError('existing_results_require_review')
    report, execution, dependencies = launcher.compose(PROJECT/'local-real/backend-runtime',
                                                        PROJECT/'docs/real-environment.json')
    launcher.check_launch_environment()
    key = launcher.credential(PROJECT/'local-real/.env')
    os.environ['DEEPSEEK_API_KEY'] = key
    os.environ['PYTHON_DOTENV_DISABLED'] = '1'
    del key
    from fastapi.testclient import TestClient
    from backend4_policy import create_app
    from strategy_recommendation.api.config import AppConfig
    memory = output/'isolated-memory.db'
    if memory.exists():
        raise RuntimeError('existing_isolated_database_requires_review')
    app = create_app(AppConfig(memory, PROJECT/'local-real/deepseek-run/movies.db', execution),
                     dependencies=dependencies)
    state = {'status': 'running', 'scope': 'isolated real-model verification',
             'started_at': datetime.now(timezone.utc).isoformat(), 'operations': []}

    def save():
        temp = results_path.with_suffix('.tmp')
        temp.write_text(json.dumps(state, ensure_ascii=False, indent=2)+'\n', encoding='utf8')
        temp.replace(results_path)

    with results_path.open('x', encoding='utf8') as file:
        json.dump(state, file)
    from backend4_dialogue import Conversation
    from strategy_recommendation.adapters.real_recommender import RecommenderAdapter
    from strategy_recommendation.adapters.real_extractor import ExtractorAdapter
    original_generate = Conversation._generate
    original_adapter = RecommenderAdapter.generate
    original_extractor = ExtractorAdapter.extract
    def record_extractor(adapter, **arguments):
        def recorded_extract(**kwargs):
            result = adapter.extract_call(**kwargs)
            state.setdefault('extractor_steps', []).append({k: result[k] for k in
                ('status', 'error_message', 'candidates', 'current_request', 'raw_parsed') if k in result})
            save()
            return result
        return original_extractor(replace(adapter, extract_call=recorded_extract), **arguments)
    def record_adapter(adapter, **arguments):
        def recorded_call(**kwargs):
            result = adapter.llm_call(**kwargs)
            state.setdefault('model_envelopes', []).append({
                'success': result.get('success'), 'error': result.get('error'),
                'parsed_type': type(result.get('parsed')).__name__,
                'content_excerpt': (result.get('content') or '')[:500]})
            save()
            return result
        return original_adapter(replace(adapter, llm_call=recorded_call), **arguments)
    def record_generate(conversation, task, system, payload):
        try:
            result = original_generate(conversation, task, system, payload)
        except Exception as error:
            state.setdefault('model_steps', []).append({'task': task, 'error_type': type(error).__name__})
            save()
            raise
        state.setdefault('model_steps', []).append({'task': task, 'result': result})
        save()
        return result

    with (patch.object(Conversation, '_generate', record_generate),
          patch.object(RecommenderAdapter, 'generate', record_adapter),
          patch.object(ExtractorAdapter, 'extract', record_extractor), TestClient(app) as client):
        def call(path, body, label):
            operation = {'label': label, 'path': path, 'body': body, 'state': 'pending'}
            state['operations'].append(operation); save()
            started = time.monotonic()
            response = client.post('/api/v1'+path, json=body)
            result = response.json()
            operation.update(state='confirmed', http_status=response.status_code,
                             elapsed_seconds=round(time.monotonic()-started, 2), response=result)
            save()
            if not 200 <= response.status_code < 300:
                raise AssertionError(label+'_http_failure')
            return result

        user = 7
        sid = call('/sessions', {'user_id': user, 'request_id': str(uuid.uuid4())}, 'create')['session_id']
        state['session_id'] = sid

        def chat(text, label, count=0, strategy='all'):
            body = {'user_id': user, 'session_id': sid, 'request_id': str(uuid.uuid4()),
                    'strategy': strategy, 'message': text}
            result = call('/chat', body, label)
            print(json.dumps({'label': label, 'status': result['status'], 'picks': len(result['recommendations']),
                              'reply': result['reply']}, ensure_ascii=False), flush=True)
            assert result['status'] == 'success', label+'_not_success'
            assert len(result['recommendations']) == count, label+'_recommendation_count'
            assert result['reply'] and '自然语言回复暂时不可用' not in result['reply'], label+'_not_natural'
            return body, result

        try:
            chat('你好，今天想和你聊聊天。', 'greeting')
            _, negative = chat('我长期不喜欢战争电影，请记住，以后选片时考虑。', 'synthetic_negative')
            assert '战争' in negative['reply']
            _, partner = chat('我的伴侣一直喜欢纪录片。这是伴侣的喜好，不是我的，请记住。', 'synthetic_partner')
            assert '伴侣' in partner['reply'] and '纪录' in partner['reply']
            _, watched = chat('我昨天看了《测试电影甲》（2004），很喜欢。', 'synthetic_watched')
            assert '测试电影甲' in watched['reply']
            _, question = chat('我伴侣喜欢什么类型的电影？', 'partner_memory_question')
            assert '纪录' in question['reply']
            _, context = chat('我刚才说昨天看了哪部电影？', 'context_followup')
            assert '测试电影甲' in context['reply']
            records = client.get(f'/api/v1/users/{user}/memories').json()['memories']
            assert any(m['about']=='self' and m['value']=='war' and m['sentiment']=='dislike' and m['layer']=='long' for m in records)
            assert any(m['about']=='partner' and m['value']=='documentary' and m['sentiment']=='like' for m in records)
            assert not any(m['about']=='self' and m['value']=='documentary' for m in records)
            assert any(m['type']=='movie' and m['seen']=='yes' and m['sentiment']=='like' and m['movie_year']==2004 for m in records)
            state['memories_before_recommendation'] = records; save()
            body, picks = chat('现在请给我的伴侣推荐两部纪录片，并说明原因。', 'explicit_recommendation', 2)
            _, why = chat('为什么推荐第一部？我是在问原因，不是让你再推荐。', 'explain_previous_pick')
            assert picks['recommendations'][0]['title'].casefold() in why['reply'].casefold() or '第一部' in why['reply']
            chat('暂时不要推荐了。我现在只想聊电影。', 'explicit_no_recommendation')
            _, no = chat('我之前说过我伴侣喜欢什么吗？', 'no_memory_boundary', strategy='no')
            assert not no['used_memory_ids']
            history = client.get(f'/api/v1/sessions/{sid}/messages', params={'user_id': user}).json()['messages']
            replay = call('/chat', body, 'completed_request_replay')
            assert replay == picks
            assert client.get(f'/api/v1/sessions/{sid}/messages', params={'user_id': user}).json()['messages'] == history
            for operation in state['operations']:
                if operation['path'] == '/chat':
                    result = operation['response']
                    saved = next(m for m in history if m['role']=='assistant' and m['turn_id']==result['turn_id'])
                    assert saved['text'] == result['reply'] and saved['recommendations'] == result['recommendations']
            call(f'/sessions/{sid}/end', {'user_id': user}, 'end_isolated_session')
            state.update(status='passed', new_chat_turns=10, memory_assertions='passed',
                         history_and_replay='passed', user_business_database='not_opened')
            save()
            print(json.dumps({'status': 'passed', 'new_chat_turns': 10, 'scope': 'isolated real model'}), flush=True)
            return 0
        except Exception as error:
            state.update(status='stopped', error={'type': type(error).__name__})
            if isinstance(error, AssertionError):
                state['error']['check'] = str(error)
            save()
            print(json.dumps({'status': 'stopped', **state['error']}), flush=True)
            return 1


if __name__ == '__main__':
    raise SystemExit(main())
