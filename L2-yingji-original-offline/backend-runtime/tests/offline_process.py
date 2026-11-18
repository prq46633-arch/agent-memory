"""Sanitized offline children; no inherited credentials or producer imports.

The parent owns a standard temporary directory for the entire child lifetime.
Windows directory discovery uses the OS API, not environment/registry discovery.
"""
from pathlib import Path
import os
import subprocess
import tempfile


def child_environment(temp_root):
    root = Path(temp_root).resolve(strict=True)
    if not root.is_dir():
        raise ValueError("invalid_offline_temp_root")
    env = {
        "TEMP": str(root), "TMP": str(root), "TMPDIR": str(root),
        "HOME": str(root), "USERPROFILE": str(root),
        "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUTF8": "1",
        "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
    }
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        get_directory = ctypes.windll.kernel32.GetWindowsDirectoryW
        get_directory.argtypes = [wintypes.LPWSTR, wintypes.UINT]
        get_directory.restype = wintypes.UINT
        buffer = ctypes.create_unicode_buffer(32768)
        length = get_directory(buffer, len(buffer))
        if not length or length >= len(buffer):
            raise RuntimeError("windows_directory_unavailable")
        env["SYSTEMROOT"] = buffer.value
        env["WINDIR"] = buffer.value
    return env


def run_isolated(command):
    """Keep the owned temp root until child exit, including failure."""
    with tempfile.TemporaryDirectory(prefix="agent-memory-offline-") as directory:
        return subprocess.run(command, env=child_environment(directory),
                              capture_output=True, text=True, encoding="utf-8")
