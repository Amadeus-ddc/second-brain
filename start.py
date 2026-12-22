"""Cross-platform launcher. Keep dependencies, generated data and sources apart."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
TOOLS = ROOT / "tools" / "mempalace"
ENV = ROOT / ".venv"
PYTHON = ENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def launch(executable, args):
    command = [str(executable), "-B", *args]
    if os.name == "nt":
        raise SystemExit(subprocess.call(command))
    os.execv(str(executable), command)


def main():
    if sys.version_info < (3, 10):
        raise SystemExit("请先安装 Python 3.10 或更新版本。")
    if os.name != "nt":
        os.umask(0o077)
    os.environ["PYTHONUTF8"] = "1"
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    args = sys.argv[1:]
    if not args:
        args = ["demo"]
    try:
        import sqlite3
        import yaml

        if not sqlite3.sqlite_version or not hasattr(yaml, "safe_load"):
            raise ImportError
    except ImportError:
        if os.environ.get("_BRAIN_VENV_RETRY"):
            raise SystemExit("请检查 Python 的 SQLite 和 PyYAML 安装。")
        if not PYTHON.exists():
            print("正在项目内创建 .venv 并安装 PyYAML…", file=sys.stderr)
            subprocess.run([sys.executable, "-m", "venv", str(ENV)], stdout=sys.stderr, check=True)
        if subprocess.call([str(PYTHON), "-c", "import yaml"], stderr=subprocess.DEVNULL):
            subprocess.run(
                [
                    str(PYTHON),
                    "-m",
                    "pip",
                    "install",
                    "--disable-pip-version-check",
                    "-r",
                    str(TOOLS / "requirements.txt"),
                ],
                stdout=sys.stderr,
                check=True,
            )
        os.environ["_BRAIN_VENV_RETRY"] = "1"
        launch(PYTHON, [str(ROOT / "start.py"), *args])
    if args[0] == "demo":
        args = ["--demo", "open", *args[1:]]
    if args[0] == "--demo":
        from datetime import datetime, timedelta, timezone

        day = datetime.now(timezone(timedelta(hours=8))).date().isoformat()
        os.environ["BRAIN_VAULT"] = str(ROOT / ".demo" / day)
        os.environ["_BRAIN_DEMO"] = "1"
        args = args[1:] or ["open"]
    else:
        os.environ.pop("_BRAIN_DEMO", None)
    if args[0] == "open":
        args = ["serve", "--inbox", "--open", *args[1:]]
    launch(sys.executable, [str(TOOLS / "brain_cli.py"), *args])


if __name__ == "__main__":
    main()
