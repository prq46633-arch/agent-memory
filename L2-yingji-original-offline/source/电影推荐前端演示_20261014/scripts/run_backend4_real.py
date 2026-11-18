"""Compose pinned model factories plus the local recommendation policy on v1.0.

Preflight imports no extractor and reads no credential. Serving requires an
explicit local key, uses an isolated memory DB and movie DB copy, and binds
loopback with one worker. No fallback to Mock and no outer model retry.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys

sys.dont_write_bytecode = True
PROJECT = Path(__file__).resolve().parents[1]
MOVIE_HASH = 'c16ee024d811fc8701aa28276d31f3114a6bf9425ac3eeea47452e94d3c5217d'
MODEL_ENDPOINT = 'https://api.deepseek.com/chat/completions'


class ReadinessBlocked(Exception):
    def __init__(self, code, hint, provider_status=None):
        self.code, self.hint, self.provider_status = code, hint, provider_status
        super().__init__(code)


def windows_token_is_restricted():
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    advapi = ctypes.WinDLL('advapi32', use_last_error=True)
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    advapi.OpenProcessToken.argtypes = (wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE))
    advapi.OpenProcessToken.restype = wintypes.BOOL
    advapi.IsTokenRestricted.argtypes = (wintypes.HANDLE,)
    advapi.IsTokenRestricted.restype = wintypes.BOOL
    token = wintypes.HANDLE()
    if not advapi.OpenProcessToken(kernel.GetCurrentProcess(), 0x0008, ctypes.byref(token)):
        raise ReadinessBlocked('launch_environment_check_failed',
            'Cannot verify the Windows launch environment. Start this service from a normal local terminal.')
    try:
        return bool(advapi.IsTokenRestricted(token))
    finally:
        kernel.CloseHandle(token)


def check_launch_environment():
    if sys.platform == 'win32' and windows_token_is_restricted():
        raise ReadinessBlocked('restricted_network_environment',
            'This Windows process has a restricted token. Start start-real.cmd from a normal local terminal, '
            'or use an explicitly approved network-capable execution environment. No database was opened.')


def check_service_port(port):
    import socket
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            if hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
                listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            listener.bind(('127.0.0.1', port))
    except OSError:
        raise ReadinessBlocked('service_port_unavailable',
            'The local service port is unavailable. Keep an existing service running, or resolve the port conflict before starting.') from None


def _network_permission_denied(error):
    queue, seen = [error], set()
    while queue and len(seen) < 30:
        item = queue.pop()
        if not isinstance(item, BaseException) or id(item) in seen:
            continue
        seen.add(id(item))
        if isinstance(item, PermissionError) or getattr(item, 'winerror', None) == 10013:
            return True
        queue.extend((item.__cause__, item.__context__, getattr(item, 'reason', None)))
        queue.extend(value for value in item.args if isinstance(value, BaseException))
    return False


def probe_model_connection(key, *, post=None):
    # One independent generic probe, before touching business databases. No user chat is replayed.
    # Use the same approved endpoint, transport, model, token limit and timeouts as production.
    if post is None:
        from strategy_recommendation.api.safe_transport import TransportPolicy, SafeTransportFactory
        from strategy_recommendation.api.transport_binding import API_URL
        if API_URL != MODEL_ENDPOINT:
            raise ReadinessBlocked('model_endpoint_mismatch', 'The pinned model endpoint must be reviewed.')
        post = SafeTransportFactory(TransportPolicy((API_URL,))).create()
    payload = {'model': 'deepseek-chat', 'messages': [{'role': 'user',
               'content': 'Return only the JSON object {"ok":true}.'}],
               'max_tokens': 8192, 'stream': False, 'temperature': 0}
    try:
        response = post(MODEL_ENDPOINT, headers={'Authorization': 'Bearer ' + key,
                        'Content-Type': 'application/json'},
                        data=json.dumps(payload).encode('utf-8'), timeout=120)
    except Exception as error:
        if _network_permission_denied(error):
            raise ReadinessBlocked('model_network_permission_denied',
                'Windows denied the model connection. Use a network-capable launch environment.') from None
        raise ReadinessBlocked('model_connection_failed',
            'The model connection failed. Check network and TLS access to the pinned provider, then start again.') from None
    status = response.status_code
    if status != 200:
        failures = {
            401: ('model_auth_failed', 'The provider rejected the credential. Check the local key and start again.'),
            403: ('model_auth_failed', 'The provider denied access. Check the credential and provider permissions.'),
            402: ('model_account_unavailable', 'The provider rejected account availability. Check the provider account.'),
            429: ('model_rate_limited', 'The provider is rate-limiting requests. Wait before starting again.'),
        }
        code, hint = failures.get(status, ('model_http_error',
            'The provider returned a non-success status. Resolve provider availability before starting.'))
        raise ReadinessBlocked(code, hint, status)
    try:
        choice = response.json()['choices'][0]
        content = choice['message']['content']
        if not isinstance(content, str) or not content.strip() or choice.get('finish_reason') == 'length':
            raise ValueError()
        clean = content.strip()
        if clean.startswith('```json'):
            clean = clean[7:]
        elif clean.startswith('```'):
            clean = clean[3:]
        if clean.rstrip().endswith('```'):
            clean = clean.rstrip()[:-3]
        parsed = json.loads(clean.strip())
        if type(parsed) is not dict or set(parsed) != {'ok'} or parsed['ok'] is not True:
            raise ValueError()
    except (KeyError, IndexError, TypeError, ValueError):
        raise ReadinessBlocked('model_probe_invalid_response',
            'The model probe did not return its expected JSON. The service was not started.') from None
    return {'status': 'model_connection_passed', 'model': 'deepseek-chat', 'provider_http_status': 200}


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--backend-root', type=Path, required=True)
    p.add_argument('--environment', type=Path, default=PROJECT/'docs/real-environment.json')
    p.add_argument('--env-file', type=Path)
    p.add_argument('--preflight-only', action='store_true')
    p.add_argument('--check-only', action='store_true', help='Check launch permissions, credential and one real model call without opening a business database')
    p.add_argument('--work-dir', type=Path)
    p.add_argument('--resume', action='store_true', help='Reuse only a matching, previously prepared real work directory')
    p.add_argument('--movie-source', type=Path)
    p.add_argument('--port', type=int, default=8002)
    p.add_argument('--frontend-origin', default='http://127.0.0.1:8765')
    return p


def compose(root, environment):
    root = root.resolve(strict=True)
    sys.path[:0] = [str(root/'src'), str(root)]
    from strategy_recommendation.api.safe_transport import TransportPolicy, SafeTransportFactory
    from strategy_recommendation.api.transport_binding import API_URL, approved_real_configuration
    from strategy_recommendation.api.real_preflight import preflight_real_dependencies
    from strategy_recommendation.api.fixed_source_provider import FixedSourceProvider
    from strategy_recommendation.api.real_loaders import RealModelLoaders
    from strategy_recommendation.request_coordinator import ExecutionConfig
    expected = json.loads(environment.read_text(encoding='utf-8'))
    policy = TransportPolicy((API_URL,))
    real = approved_real_configuration(policy)
    execution = ExecutionConfig(candidate_limit=100, candidate_seed=7,
                                max_recommendations=3, k=10, dependency_profile=real.profile)
    report = preflight_real_dependencies(root, real, execution,
        expected_dependency_versions=expected['dependencies'],
        expected_python=tuple(expected['python']), expected_bits=expected['bits'],
        transport_policy=policy)
    provider = FixedSourceProvider(root, real, SafeTransportFactory(policy))
    return report, execution, RealModelLoaders(real, provider).factories()


def credential(env_file):
    key = os.environ.get('DEEPSEEK_API_KEY', '').strip()
    if not key and env_file:
        from dotenv import dotenv_values
        key = (dotenv_values(env_file.resolve(strict=True)).get('DEEPSEEK_API_KEY') or '').strip()
    if not key or key.lower() in {'your_api_key_here', 'your-api-key', 'sk-xxx', 'replace-me'}:
        raise ValueError('credential_missing')
    return key


def prepare_workspace(work, backend, source, report, resume=False):
    work, backend, source = work.resolve(), backend.resolve(), source.resolve(strict=True)
    if (work.is_relative_to(backend) or backend.is_relative_to(work)
            or work.is_relative_to(Path(sys.prefix).resolve()) or source.is_relative_to(work)):
        raise ValueError('new_isolated_work_dir_required')
    if hashlib.sha256(source.read_bytes()).hexdigest() != MOVIE_HASH:
        raise ValueError('movie_source_hash_mismatch')
    movie = work/'movies.db'
    if resume:
        manifest = work/'preflight.json'
        if (not manifest.is_file() or json.loads(manifest.read_text(encoding='utf-8')) != report
                or movie.is_symlink() or (work/'memories.db').is_symlink()
                or not movie.is_file() or hashlib.sha256(movie.read_bytes()).hexdigest() != MOVIE_HASH):
            raise ValueError('resume_manifest_or_movie_mismatch')
    else:
        if work.exists():
            raise ValueError('new_isolated_work_dir_required')
        work.mkdir(parents=True)
        shutil.copyfile(source, movie)
        if hashlib.sha256(movie.read_bytes()).hexdigest() != MOVIE_HASH:
            raise ValueError('movie_copy_hash_mismatch')
        (work/'preflight.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    return work, movie


def main(argv=None):
    args = parser().parse_args(argv)
    # Static gate deliberately precedes all credential reads and DB writes.
    report, execution, dependencies = compose(args.backend_root, args.environment)
    print(json.dumps(report), flush=True)
    if args.preflight_only:
        return 0
    if not args.check_only and (args.work_dir is None or args.movie_source is None or not 1 <= args.port <= 65535):
        raise ValueError('work_dir_movie_source_and_valid_port_required')
    if args.frontend_origin != 'http://127.0.0.1:8765':
        raise ValueError('explicit_8765_loopback_origin_required')
    check_launch_environment()
    if not args.check_only:
        check_service_port(args.port)
    key = credential(args.env_file)
    print(json.dumps({'event': 'checking_model_connection', 'model': 'deepseek-chat',
                      'business_database': 'not_opened'}), flush=True)
    readiness = probe_model_connection(key)
    print(json.dumps(readiness), flush=True)
    if args.check_only:
        return 0
    work, movie = prepare_workspace(args.work_dir, args.backend_root, args.movie_source, report, args.resume)
    # Producer load_dotenv is disabled; only the explicit local credential is used.
    os.environ['DEEPSEEK_API_KEY'] = key
    os.environ['PYTHON_DOTENV_DISABLED'] = '1'
    del key
    # Tracked local policy; pinned producer/storage sources stay byte-for-byte intact.
    sys.path.insert(0, str(PROJECT/'scripts'))
    from backend4_policy import create_app, POLICY_VERSION
    from backend4_dialogue import DIALOGUE_VERSION
    from backend4_viewing import VERSION as VIEWING_VERSION
    from backend4_constraints import VERSION as CONSTRAINTS_VERSION
    from backend4_semantics import VERSION as SEMANTICS_VERSION
    from backend4_ranking import VERSION as RANKING_VERSION
    from backend4_evidence import VERSION as EVIDENCE_VERSION
    from backend4_observability import VERSION as TRACE_VERSION
    from backend4_feedback import VERSION as FEEDBACK_VERSION
    from backend4_language import VERSION as LANGUAGE_VERSION
    from backend4_web_search import provider_from_config, VERSION as WEB_SEARCH_VERSION
    from strategy_recommendation.api.config import AppConfig
    search_provider = provider_from_config(args.env_file)
    app = create_app(AppConfig(work/'memories.db', movie, execution,
                               cors_origins=(args.frontend_origin,)), dependencies=dependencies,
                     search_provider=search_provider)
    print(json.dumps({'event':'starting', 'dependency_mode':'real', 'model_connection':'passed', 'port':args.port,
                      'model':'deepseek-chat', 'recommendation_policy':POLICY_VERSION,
                      'web_search_version':WEB_SEARCH_VERSION,
                      'web_search_provider':search_provider.name if search_provider else 'off',
                      'policy_sha256':hashlib.sha256((PROJECT/'scripts/backend4_policy.py').read_bytes()).hexdigest(),
                      'constraints_version':CONSTRAINTS_VERSION,
                      'optimization_version':'five-part-optimization-v1',
                      'semantics_version':SEMANTICS_VERSION,'ranking_version':RANKING_VERSION,
                      'feedback_version':FEEDBACK_VERSION,
                      'feedback_sha256':hashlib.sha256((PROJECT/'scripts/backend4_feedback.py').read_bytes()).hexdigest(),
                      'evidence_version':EVIDENCE_VERSION,'trace_version':TRACE_VERSION,
                      'optimization_sha256':{name:hashlib.sha256((PROJECT/'scripts'/name).read_bytes()).hexdigest()
                          for name in ('backend4_semantics.py','backend4_ranking.py','backend4_evidence.py','backend4_observability.py')},
                      'constraints_sha256':hashlib.sha256((PROJECT/'scripts/backend4_constraints.py').read_bytes()).hexdigest(),
                      'subject_policy_sha256':hashlib.sha256((PROJECT/'scripts/backend4_subjects.py').read_bytes()).hexdigest(),
                      'dialogue_version':DIALOGUE_VERSION,
                      'reply_language_version':LANGUAGE_VERSION,
                      'reply_language_sha256':hashlib.sha256((PROJECT/'scripts/backend4_language.py').read_bytes()).hexdigest(),
                      'dialogue_sha256':hashlib.sha256((PROJECT/'scripts/backend4_dialogue.py').read_bytes()).hexdigest(),
                      'session_visibility':'persistent-hide-restore-v1',
                      'viewing_version':VIEWING_VERSION,
                      'memory_input_version':'manual-memory-input-v1',
                      'memory_input_sha256':hashlib.sha256((PROJECT/'scripts/backend4_memory_inputs.py').read_bytes()).hexdigest(),
                      'viewing_sha256':hashlib.sha256((PROJECT/'scripts/backend4_viewing.py').read_bytes()).hexdigest(),
                      'session_visibility_sha256':hashlib.sha256((PROJECT/'scripts/backend4_sessions.py').read_bytes()).hexdigest(),
                      'work_dir':str(work)}), flush=True)
    import uvicorn
    uvicorn.run(app, host='127.0.0.1', port=args.port, workers=1,
                access_log=False, log_level='warning')
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except Exception as error:
        # Never emit raw exceptions, environment, prompts, model responses or key.
        code = getattr(error, 'code', None)
        if not isinstance(code, str):
            code = str(error) if isinstance(error, ValueError) and str(error) in {
                'credential_missing','work_dir_movie_source_and_valid_port_required',
                'explicit_8765_loopback_origin_required','new_isolated_work_dir_required',
                'movie_source_hash_mismatch','movie_copy_hash_mismatch',
                'resume_manifest_or_movie_mismatch'} else 'real_startup_failed'
        result = {'status':'blocked', 'code':code}
        if isinstance(error, ReadinessBlocked):
            result['hint'] = error.hint
            if error.provider_status is not None:
                result['provider_http_status'] = error.provider_status
        print(json.dumps(result), flush=True)
        raise SystemExit(2)
