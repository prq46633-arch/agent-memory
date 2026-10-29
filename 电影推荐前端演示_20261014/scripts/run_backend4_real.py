"""Compose the existing backend real factories without changing backend source or v1.0.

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


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--backend-root', type=Path, required=True)
    p.add_argument('--environment', type=Path, default=PROJECT/'docs/real-environment.json')
    p.add_argument('--env-file', type=Path)
    p.add_argument('--preflight-only', action='store_true')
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
    key = credential(args.env_file)
    if args.work_dir is None or args.movie_source is None or not 1 <= args.port <= 65535:
        raise ValueError('work_dir_movie_source_and_valid_port_required')
    if args.frontend_origin != 'http://127.0.0.1:8765':
        raise ValueError('explicit_8765_loopback_origin_required')
    work, movie = prepare_workspace(args.work_dir, args.backend_root, args.movie_source, report, args.resume)
    # Producer load_dotenv is disabled; only the explicit local credential is used.
    os.environ['DEEPSEEK_API_KEY'] = key
    os.environ['PYTHON_DOTENV_DISABLED'] = '1'
    del key
    from strategy_recommendation.api.app import create_app
    from strategy_recommendation.api.config import AppConfig
    app = create_app(AppConfig(work/'memories.db', movie, execution,
                               cors_origins=(args.frontend_origin,)), dependencies=dependencies)
    print(json.dumps({'event':'starting', 'dependency_mode':'real', 'port':args.port,
                      'model':'deepseek-chat', 'work_dir':str(work)}), flush=True)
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
        print(json.dumps({'status':'blocked', 'code':code}), flush=True)
        raise SystemExit(2)
