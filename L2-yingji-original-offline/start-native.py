#!/usr/bin/env python3
"""Run the packaged application and local DeepSeek as an ordinary Linux user."""
import fcntl
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import platform
import shutil
import signal
import socket
import subprocess
import sys
import tarfile
import tempfile
import time
from urllib.error import URLError
from urllib.request import ProxyHandler, build_opener


PACKAGE = Path(__file__).resolve().parent
IMAGE = PACKAGE / 'images' / 'yingji-linux-amd64.tar'
IMAGE_SHA256 = '6f87217a0cb6e80b9f34f501247d5db82e8a20cd8959cfa70ca468c87a8441a0'
IMAGE_TAG = 'yingji-offline:25d5ccf-linux-amd64'
MODEL = PACKAGE / 'models' / 'DeepSeek-R1-Distill-Llama-8B-Q4_K_M.gguf'
MODEL_SHA256 = 'e42c90cb131c7f569364b2cc039ec03b40bc1e648090fc03470f07e3bcde6428'
USE_VLLM = os.environ.get('LM_BACKEND', '').lower() == 'vllm'
MODEL_NAME = ((os.environ.get('VLLM_MODEL_NAME') or 'Qwen3-8B') if USE_VLLM
              else 'deepseek-r1-distill-llama-8b')
# Keep DeepSeek's role tokens without prefilling a thinking block before JSON output.
JSON_CHAT_TEMPLATE = (
    '{{ bos_token }}{% for message in messages %}'
    "{% if message['role'] == 'user' %}{{ '<｜User｜>' + message['content'] }}"
    "{% elif message['role'] == 'assistant' %}{{ '<｜Assistant｜>' + message['content'] + eos_token }}"
    "{% elif message['role'] == 'system' %}{{ message['content'] }}{% endif %}"
    "{% endfor %}{% if add_generation_prompt %}{{ '<｜Assistant｜>' }}{% endif %}"
)
RUNTIME_PATHS = ('app', 'opt/llama', 'usr/local/bin/python3.12', 'usr/local/lib',
                 'usr/lib/x86_64-linux-gnu')


def sha256_file(path):
    digest = hashlib.sha256()
    with path.open('rb') as source:
        for chunk in iter(lambda: source.read(4 * 1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def verify_model(cache):
    if not MODEL.is_file():
        raise RuntimeError(f'Model file is missing: {MODEL}')
    model_stat = MODEL.stat()
    signature = [MODEL_SHA256, model_stat.st_dev, model_stat.st_ino,
                 model_stat.st_size, model_stat.st_mtime_ns, model_stat.st_ctime_ns]
    stamp = cache / 'verified-model.json'
    try:
        if json.loads(stamp.read_text(encoding='utf-8')) == signature:
            return
    except (FileNotFoundError, ValueError):
        pass
    print('Verifying local DeepSeek weights (4.92 GB on first start)...', flush=True)
    if sha256_file(MODEL) != MODEL_SHA256:
        raise RuntimeError('DeepSeek model checksum mismatch. Transfer the model file again.')
    stamp.write_text(json.dumps(signature), encoding='utf-8')


def extract_runtime(archive, root):
    with tarfile.open(archive, 'r:') as image:
        manifest = json.load(image.extractfile('manifest.json'))
        record = next((row for row in manifest if IMAGE_TAG in (row.get('RepoTags') or [])), None)
        if record is None:
            raise RuntimeError('The archive does not contain the pinned Yingji image.')
        for layer_name in record['Layers']:
            with tarfile.open(fileobj=image.extractfile(layer_name), mode='r|*') as layer:
                for member in layer:
                    name = member.name[2:] if member.name.startswith('./') else member.name
                    if not any(name == prefix or name.startswith(prefix + '/') for prefix in RUNTIME_PATHS):
                        continue
                    parts = PurePosixPath(name).parts
                    if '..' in parts or any(part.startswith('.wh.') for part in parts):
                        raise RuntimeError(f'Unsupported image layer entry: {name}')
                    destination = root.joinpath(*parts)
                    destination.parent.resolve().relative_to(root)
                    if member.isdir():
                        destination.mkdir(parents=True, exist_ok=True)
                        continue
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    if destination.is_symlink() or destination.is_file():
                        destination.unlink()
                    if member.issym():
                        target = destination.parent / member.linkname
                        target.resolve().relative_to(root)
                        destination.symlink_to(member.linkname)
                    elif member.isfile():
                        with layer.extractfile(member) as source, destination.open('wb') as output:
                            shutil.copyfileobj(source, output)
                        destination.chmod(member.mode & 0o777)
                    else:
                        raise RuntimeError(f'Unsupported image layer entry: {name}')


def prepare_runtime(cache):
    root = cache / ('image-' + IMAGE_SHA256[:12])
    if root.is_dir():
        return root
    if not IMAGE.is_file():
        raise RuntimeError(f'Existing image archive is missing: {IMAGE}')
    print('Verifying and extracting the packaged runtime (first start only)...', flush=True)
    if sha256_file(IMAGE) != IMAGE_SHA256:
        raise RuntimeError('Image archive checksum mismatch.')
    with tempfile.TemporaryDirectory(prefix='extract-', dir=cache) as directory:
        staging = Path(directory) / 'root'
        staging.mkdir()
        extract_runtime(IMAGE, staging)
        staging.rename(root)
    return root


def local_ports(web_port):
    with socket.socket() as web, socket.socket() as model:
        web.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        web.bind(('127.0.0.1', web_port))
        model.bind(('127.0.0.1', 0))
        return model.getsockname()[1]


def stop_processes(processes):
    for process in reversed(processes):
        if process.poll() is None:
            process.terminate()
    for process in reversed(processes):
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def run_services(root, data, web_port, model_port):
    performance = 'legacy'
    if performance not in ('balanced', 'legacy'):
        raise RuntimeError('YINGJI_PERFORMANCE must be balanced or legacy.')
    startup_timeout = int(os.environ.get('YINGJI_STARTUP_TIMEOUT') or '600')
    if not 30 <= startup_timeout <= 3600:
        raise RuntimeError('YINGJI_STARTUP_TIMEOUT must be between 30 and 3600 seconds.')
    system_libs = root / 'usr/lib/x86_64-linux-gnu'
    python_prefix = root / 'usr/local'
    llama_dir = root / 'opt/llama'
    loader = system_libs / 'ld-linux-x86-64.so.2'
    library_path = os.pathsep.join(map(str, (system_libs, python_prefix / 'lib', llama_dir)))
    run_binary = [str(loader), '--inhibit-cache', '--library-path', library_path]
    env = {key: value for key, value in os.environ.items()
           if not key.startswith(('LD_', 'PYTHON', 'LLAMA_ARG_', 'GGML_', 'YINGJI_', 'DEEPSEEK_'))}
    env.update(PYTHONHOME=str(python_prefix), PYTHONNOUSERSITE='1', PYTHONDONTWRITEBYTECODE='1',
               PYTHONUNBUFFERED='1', PYTHON_DOTENV_DISABLED='1', MOVIE_WEB_SEARCH='off',
               YINGJI_APP_ROOT=str(root / 'app'),
               YINGJI_DATA_DIR=str(data), YINGJI_HTTP_HOST='127.0.0.1', YINGJI_PORT=str(web_port),
               YINGJI_LOCAL_MODEL=MODEL_NAME, YINGJI_LOCAL_MODEL_SHA256=MODEL_SHA256,
               YINGJI_MODEL_PORT=str(model_port), YINGJI_STARTUP_TIMEOUT=str(startup_timeout),
               YINGJI_PERFORMANCE=performance)
    threads = int(os.environ.get('YINGJI_THREADS') or min(len(os.sched_getaffinity(0)), 8))
    if threads < 1:
        raise RuntimeError('YINGJI_THREADS must be a positive integer.')
    launcher = PACKAGE / 'deploy' / 'server.py'
    if not launcher.is_file() or not (launcher.parent / 'local_model.py').is_file():
        raise RuntimeError('Copy the updated deploy/server.py and deploy/local_model.py into the package.')

    description = f'vLLM {MODEL_NAME}' if USE_VLLM else f'local DeepSeek on {threads} CPU threads'
    print(f'Starting Yingji with {description} (performance: {performance})...', flush=True)
    processes = []
    try:
        if not USE_VLLM:
            processes.append(subprocess.Popen(run_binary + [str(llama_dir / 'llama-server'),
                '--model', str(MODEL), '--alias', MODEL_NAME, '--host', '127.0.0.1',
                '--port', str(model_port), '--ctx-size', '8192', '--parallel', '1', '--threads', str(threads),
                '--n-gpu-layers', '0', '--cache-type-k', 'q8_0', '--cache-type-v', 'q8_0',
                '--flash-attn', 'on', '--reasoning', 'off', '--jinja', '--chat-template', JSON_CHAT_TEMPLATE,
                '--no-warmup', '--no-webui', '--verbosity', '1'],
                cwd=llama_dir, env=env, start_new_session=True))
        processes.append(subprocess.Popen(run_binary + [str(python_prefix / 'bin/python3.12'), str(launcher)],
                                          cwd=root / 'app', env=env, start_new_session=True))
        health = f'http://127.0.0.1:{web_port}/api/health'
        deadline = time.monotonic() + startup_timeout + 20
        opener = build_opener(ProxyHandler({}))
        while all(process.poll() is None for process in processes):
            try:
                with opener.open(health, timeout=2) as response:
                    if json.load(response).get('model') == MODEL_NAME:
                        break
            except (OSError, URLError, ValueError):
                pass
            if time.monotonic() >= deadline:
                raise RuntimeError('Yingji did not become ready. Check the messages above.')
            time.sleep(1)
        else:
            raise RuntimeError('A service exited during startup. Check the messages above.')
        print(f'Yingji is ready at http://127.0.0.1:{web_port}/ ({description}).', flush=True)
        while all(process.poll() is None for process in processes):
            time.sleep(1)
        raise RuntimeError('A service exited. Check the messages above.')
    finally:
        stop_processes(processes)


def main():
    if platform.system() != 'Linux' or platform.machine() != 'x86_64':
        raise RuntimeError('This delivery requires Linux x86_64.')
    if sys.version_info < (3, 8):
        raise RuntimeError('The launcher needs Python 3.8 or newer on the host.')
    os.umask(0o077)
    data = PACKAGE / 'native-data'
    data.mkdir(exist_ok=True)
    cache = Path(os.environ.get('YINGJI_RUNTIME_DIR') or PACKAGE / '.native-runtime').resolve()
    cache.mkdir(parents=True, exist_ok=True)
    web_port = int(os.environ.get('YINGJI_PORT') or '8765')
    if not 1024 <= web_port <= 65535:
        raise RuntimeError('YINGJI_PORT must be between 1024 and 65535.')
    with (data / '.run.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError('Yingji is already running from this folder.') from None
        if not USE_VLLM:
            verify_model(cache)
        runtime = prepare_runtime(cache)
        model_port = local_ports(web_port)
        run_services(runtime, data, web_port, model_port)


def interrupt(_signum, _frame):
    raise KeyboardInterrupt


if __name__ == '__main__':
    signal.signal(signal.SIGTERM, interrupt)
    if signal.getsignal(signal.SIGHUP) != signal.SIG_IGN:
        signal.signal(signal.SIGHUP, interrupt)
    try:
        main()
    except KeyboardInterrupt:
        print('\nYingji stopped. Saved data remains in native-data/.', flush=True)
    except (OSError, ValueError, RuntimeError, tarfile.TarError) as exc:
        sys.exit(f'Yingji startup: {exc}')
