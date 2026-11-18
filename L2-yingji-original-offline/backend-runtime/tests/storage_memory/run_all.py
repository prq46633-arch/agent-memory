"""一次跑完存储模块的所有测试：python tests/storage_memory/run_all.py（不需要 pytest）"""
import os, subprocess, sys, pathlib
here = pathlib.Path(__file__).parent
total_fail = 0
for f in sorted(here.glob("check_step*.py")):
    out = subprocess.run([sys.executable, str(f)], capture_output=True, text=True, encoding="utf-8",
                         env=dict(os.environ, PYTHONIOENCODING="utf-8"))
    last = (out.stdout.strip().splitlines() or ["(没有输出)"])[-1]
    print(f"{f.name:20} {last}")
    if out.returncode != 0:
        total_fail += 1
        print(out.stdout[-2000:], out.stderr[-2000:])
sys.exit(1 if total_fail else 0)
