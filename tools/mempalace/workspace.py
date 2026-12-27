"""The CLI, compiler, navigation and MCP always operate on the same data root."""

import os
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
ROOT = Path(os.environ.get("BRAIN_VAULT") or REPO / "vault").expanduser().resolve()
DEMO = os.environ.get("_BRAIN_DEMO") == "1"


def ensure_workspace():
    if ROOT == REPO or ROOT in REPO.parents:
        raise ValueError("请选择单独的资料目录，不能把源码目录或它的上层当作资料库。")
    if (ROOT / "wiki/index.md").is_file():
        return
    if ROOT.exists() and any(ROOT.iterdir()):
        raise ValueError("所选目录已有文件，请选择空目录，或使用包含 wiki/index.md 的现有资料库。")
    from starter import create

    create(ROOT, DEMO)


def options(root):
    """No access to other applications unless the vault owner opts in."""
    import json
    import re

    path = Path(root) / "sources.json"
    if DEMO or not path.exists():
        return {}
    try:
        if path.is_symlink() or not path.is_file():
            raise ValueError
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(data, dict) or set(data) - {"codex_tasks", "dialogs", "wechat_daily"}:
            raise ValueError
        dialogs = data.get("dialogs", [])
        if not isinstance(dialogs, list) or not set(dialogs) <= {"codex", "claude", "t3"}:
            raise ValueError
        tasks = data.get("codex_tasks", {})
        if not isinstance(tasks, dict) or not set(tasks) <= {"mail", "canvas", "week"}:
            raise ValueError
        if not all(
            isinstance(x, str) and re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", x) for x in tasks.values()
        ):
            raise ValueError
        if "wechat_daily" in data and not Path(data["wechat_daily"]).expanduser().is_absolute():
            raise ValueError
        return data
    except (OSError, ValueError, TypeError, RuntimeError):
        raise ValueError("请核对个人库的 sources.json，配置格式见 docs/sources.md。") from None


class Reach:
    """What may be read on this computer: this vault, plus the applications its owner linked.

    Works like the home folder in paths. Readers of an application's own records ask `allows`
    first, so an unlinked one is never opened.
    """

    def __init__(self, root, home=None, config=None):
        self.root = Path(root)
        self.home = Path(home or Path.home())
        self.options = options(self.root) if config is None else config

    def __truediv__(self, name):
        return self.home / name

    def allows(self, reader):
        return reader in self.options.get("dialogs", [])
