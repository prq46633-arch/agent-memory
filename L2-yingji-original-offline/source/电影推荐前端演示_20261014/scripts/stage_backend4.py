"""Export exact pinned Git blobs to a new local runtime; never rewrite worktree EOLs."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess

PINNED_BACKEND = '00fed3951abf1d9ff71a181b695994a3a9e38800'


def stage(source, target, include_tests=False):
    source = source.resolve(strict=True)
    target = target.resolve()
    local_runtime = source / '电影推荐前端演示_20261014' / 'local-real'
    if (target.exists() or source.is_relative_to(target)
            or (target.is_relative_to(source) and not target.is_relative_to(local_runtime))):
        raise ValueError('new_separate_runtime_required')
    def git(*args):
        return subprocess.check_output(['git','-C',str(source),*args], stderr=subprocess.DEVNULL)
    commit = git('rev-parse', PINNED_BACKEND+'^{commit}').decode().strip()
    selected=['src','movie_matcher.py']
    if include_tests: selected+=['tests','docs/strategy_recommendation','requirements-real-cp313-win32.txt','data/movie_matching/redial_v33.db']
    names = git('ls-tree','-r','--name-only',commit,'--',*selected).decode().splitlines()
    if not names or any('..' in Path(n).parts or Path(n).is_absolute() for n in names):
        raise ValueError('invalid_export_paths')
    target.mkdir(parents=True)
    hashes = {}
    for name in names:
        data = git('cat-file','blob',commit+':'+name)
        destination = target/name
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(data)
        hashes[name] = hashlib.sha256(data).hexdigest()
    report = {'backend_commit':commit,'source':'exact Git blobs, no worktree modification',
              'files':hashes}
    (target/'source-manifest.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    return report


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source-root',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--include-tests',action='store_true')
    a = p.parse_args()
    r = stage(a.source_root,a.output,a.include_tests)
    print(json.dumps({'status':'staged','backend_commit':r['backend_commit'],'files':len(r['files'])}))
