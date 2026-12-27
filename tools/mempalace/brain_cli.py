"""One local entry point. All query and UI operations are read-only against the wiki."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import runpy
import sqlite3
import subprocess
import sys
from datetime import date
from pathlib import Path

import catalog
import navigation
import semantic
import yaml
from reader import Library

HERE = Path(__file__).resolve().parent
from workspace import ROOT, ensure_workspace

OUTPUT = ROOT / "tmp/mempalace-export"
USAGE = """Second Brain · 在知识库根目录使用 ./brain <命令>

  demo | open | init             试用、打开个人库或初始化
  --demo check                   检查示例库
  search "问题" [--role project|decision|knowledge|daily|source] [--limit 5]
  read <页面名或 wiki 路径>        阅读正文与来源
  home | wake_up | status         查看项目、近况和维护情况
  resume <项目编号> [--as-of YYYY-MM-DD]
  timeline [--project 编号] [--as-of YYYY-MM-DD] [--since YYYY-MM-DD]
  review [--days 7|30] [--end YYYY-MM-DD]
  kg_query <页面>                 查看关联
  propose --help                  核对证据并预览候选记忆
  serve [--open] [--port 0] [--read-only]    在本机打开书桌
  serve --inbox --open            读定时汇总和本机对话结论
  briefing guide                  每天整理要点、项目进展和记着的事的步骤
  briefing read|save|status|card  本机私人首页要点，仅读定时汇总；card 生成手机卡片
  projects read|save|status       按项目目录核对已接入对话的最终答复
  notes read|save|status          几家 AI 共用的、记着的事
  sources status [--dialogs]     查看栏目状态，按需统计对话
  sources link|unlink <来源>      连接或断开已授权的本机来源
  sources aihot [--day 日期]      获取指定日期的 AIHOT 日报
  sources add <类别> <文件.md>    导入一份报告、对话结论或笔记
  mcp-server                      只读 stdio 服务
  build                           重建 tmp 中的检索索引
  sync [--check]                  更新或仅检查有标记的导航区块
  check                           只读检查知识层与检索状态

在命令前加 --private 可读私人页，加 --lexical 可跳过语义排序。
"""


def refresh(force=False):
    summary = OUTPUT / "status-summary.json"
    if not force and summary.is_file() and (OUTPUT / catalog.DB_NAME).is_file():
        try:
            saved = json.loads(summary.read_text(encoding="utf-8"))
            native = saved.get("catalog", {}).get("native", {})
            model_installed = (
                not native.get("available")
                and semantic.available()
                and (
                    native.get("error", "").startswith("No module named")
                    or native.get("error") in {"未安装本机检索模型", "本机语义检索已关闭"}
                )
            )
            if (
                not model_installed
                and str(saved.get("generated_at", ""))[:10] == date.today().isoformat()
                and saved.get("fingerprint")
                == runpy.run_path(str(HERE / "index-vault.py"))["fingerprint"](ROOT)
            ):
                return
        except (ValueError, OSError):
            pass
    # stdout is reserved for the answer or JSON-RPC. Do not print build logs on successful queries.
    command = [sys.executable, "-B", str(HERE / "index-vault.py"), "smoke-test"]
    run = subprocess.run(command, stdout=None if force else subprocess.PIPE, text=True, check=False)
    if run.returncode:
        if run.stdout:
            print(run.stdout, file=sys.stderr)
        raise ValueError("编译失败，尚未替换索引")


def propose(args, library):
    parser = argparse.ArgumentParser(
        prog="./brain propose", description="生成待核实的候选记忆，不写入正式 wiki"
    )
    for key in ("project", "source", "quote", "summary", "day"):
        parser.add_argument("--" + key, required=True)
    parser.add_argument("--kind", choices=sorted(catalog.KNOWN_KINDS), default="观察")
    parser.add_argument("--known", default=date.today().isoformat())
    parser.add_argument(
        "--stage", action="store_true", help="明确要求时在 inbox/markdown 保存待核对的单条候选"
    )
    opt = parser.parse_args(args)
    source = library.read(opt.source)
    if source["role"] in catalog.HIDDEN or source["status"] in ("superseded", "archived"):
        raise ValueError("请选择现行的具体来源页")
    project = library.resume(opt.project)
    day, known = catalog.valid_date(opt.day), catalog.valid_date(opt.known)
    if known < day or known > date.today().isoformat():
        raise ValueError("核对事件日与证据日期")
    quote = opt.quote.strip()
    original = (ROOT / source["vault_path"]).read_bytes()
    body = original.decode("utf-8").replace("\r\n", "\n")
    if body.startswith("---\n"):
        body = body[4:].partition("\n---\n")[2]
    if (
        len(quote) < 4
        or len(quote) > 500
        or source["body"].count(quote) != 1
        or body.count(quote) != 1
    ):
        raise ValueError("引用需在指定页面正文中唯一匹配，长度 4 至 500 字")
    if not opt.summary.strip() or len(opt.summary) > 350 or "〔私人资料〕" in quote:
        raise ValueError("请检查候选摘要和原话")
    milestone = {
        "day": day,
        "known": known,
        "kind": opt.kind,
        "summary": opt.summary.strip(),
        "evidence": source["vault_path"],
    }
    header = {
        "type": "candidate",
        "status": "draft",
        "visibility": "private" if source["private"] else "local",
        "project": opt.project,
        "target": project["vault_path"],
        "milestone": milestone,
        "quote": quote,
        "source_sha256": hashlib.sha256(original).hexdigest(),
    }
    text = (
        "---\n" + yaml.safe_dump(header, allow_unicode=True, sort_keys=False, width=160) + "---\n\n"
    )
    text += "# 待核对的记忆\n\n请核对说话人、日期、证据及适用范围。经确认再合入项目页，或按决定模板另建记录。\n"
    identifier = hashlib.sha256(text.encode()).hexdigest()[:16]
    if opt.stage:
        target = ROOT / "inbox/markdown" / ("candidate-" + identifier + ".md")
        target.parent.mkdir(exist_ok=True)
        try:
            with target.open("x", encoding="utf-8") as handle:
                handle.write(text)
        except FileExistsError:
            if target.read_text(encoding="utf-8") != text:
                raise ValueError("候选已人工修改，保留现有文件")
        print(target.relative_to(ROOT))
    else:
        print(text)


def main():
    os.umask(0o077)
    args = sys.argv[1:]
    if not args or args[0] in {"-h", "--help", "help"}:
        print(USAGE)
        return 0
    flags = []
    while args and args[0] in {"--private", "--lexical"}:
        flags.append(args.pop(0))
    if not args:
        raise ValueError("请指定命令")
    cmd, rest = args[0], args[1:]
    if cmd in {"briefing", "projects", "notes"} and "--private" in flags:
        raise ValueError("首页要点、项目进展和记着的事不使用私人日记入口。")
    ensure_workspace()
    if cmd == "init":
        print(ROOT)
        return 0
    if cmd == "build":
        if rest:
            raise ValueError("build 不接受路径，请在目标知识库中执行")
        refresh(True)
        return 0
    if cmd == "sync":
        if rest not in ([], ["--check"]):
            raise ValueError("仅支持 ./brain sync [--check]")
        rc = navigation.update(ROOT, check=bool(rest))
        if not rest:
            refresh()
        return rc
    refresh()
    lib = Library(OUTPUT, private="--private" in flags, vectors="--lexical" not in flags)
    from starter import demo_focus

    demo_focus(ROOT, lib)
    if cmd == "sources":
        from sources import command

        if flags:
            raise ValueError("请直接用 sources 命令。导入笔记时用 --visibility 指定可见性。")
        return command(ROOT, lib, rest)
    if cmd in {"briefing", "projects", "notes"}:
        if cmd == "projects":
            from progress import command
        elif cmd == "notes":
            from notes import command
        else:
            from briefing import command

        return command(ROOT, lib, rest)
    if cmd == "serve":
        from local_server import serve

        def follow():
            # A page written from the window also shows up in the generated lists.
            navigation.update(ROOT, quiet=True)
            refresh()

        return serve(lib, rest, refresh=follow)
    if cmd == "propose":
        propose(rest, lib)
        return 0
    if cmd == "check":
        from verify import verify

        if rest:
            raise ValueError("check 不接受额外参数")
        return verify(ROOT, OUTPUT, private=lib.private)
    command = [sys.executable, "-B", str(HERE / "query-adapter.py"), *flags, *args]
    if os.name == "nt":
        return subprocess.call(command)
    os.execv(sys.executable, command)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError, sqlite3.Error) as error:
        print(str(error), file=sys.stderr)
        sys.exit(1)
