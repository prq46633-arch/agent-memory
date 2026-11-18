"""让 pytest 也能跑存储模块的测试。

存储模块的测试是脚本写法（check_step1.py ~ check_step7.py），每个脚本里有几十项检查，
最后用 sys.exit 报告结果。pytest 只会收集 test_*.py，所以这些脚本不会被它直接导入
（直接导入的话 sys.exit 会让整个 pytest 中断，连带④的测试也跑不了）。

这个文件把每个脚本当成一个 pytest 用例：在子进程里运行，退出码为 0 就算通过，
失败时把脚本的输出打印出来，能看到是哪一项检查没过。

两种跑法都可以：
    pytest tests/storage_memory                 # 和④的测试一起用 pytest 跑
    python tests/storage_memory/run_all.py      # 不装 pytest 也能跑
"""
import os
import pathlib
import subprocess
import sys

import pytest

HERE = pathlib.Path(__file__).parent
SCRIPTS = sorted(HERE.glob("check_step*.py"))


@pytest.mark.parametrize("script", SCRIPTS, ids=lambda p: p.stem)
def test_storage_memory(script):
    # 统一用 UTF-8 传输中文输出。Windows 默认是 GBK，不指定的话失败信息会变成乱码
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    r = subprocess.run([sys.executable, str(script)], capture_output=True,
                       text=True, encoding="utf-8", env=env)
    failed = [line for line in r.stdout.splitlines() if "FAIL" in line]
    assert r.returncode == 0, "\n".join(failed) + "\n" + r.stdout[-2000:] + r.stderr[-2000:]
