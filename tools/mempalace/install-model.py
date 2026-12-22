"""Explicit, one-off download of the pinned tokenizer and ONNX weights. No notes are read."""

import hashlib
import os
import subprocess
import tempfile
from pathlib import Path

from semantic import FILES, MODEL, REVISION, asset

BASE = "https://huggingface.co/Xenova/bge-small-zh-v1.5/resolve/" + REVISION


def install():
    os.umask(0o077)
    MODEL.mkdir(parents=True, exist_ok=True)
    for name, digest in FILES.items():
        target = MODEL / Path(name).name
        if target.exists() or target.is_symlink():
            asset(name)  # Never replace unexpected local files.
            continue
        with tempfile.TemporaryDirectory(dir=MODEL) as tmp:
            staging = Path(tmp) / target.name
            subprocess.run(
                [
                    "curl",
                    "--disable",
                    "--proto",
                    "=https",
                    "--proto-redir",
                    "=https",
                    "--location",
                    "--silent",
                    "--show-error",
                    "--fail",
                    "--retry",
                    "2",
                    "--max-time",
                    "180",
                    f"{BASE}/{name}",
                    "-o",
                    str(staging),
                ],
                check=True,
            )
            if hashlib.sha256(staging.read_bytes()).hexdigest() != digest:
                raise ValueError(f"文件校验失败 {name}")
            os.link(staging, target)
            asset(name)
    print("本地模型及分词器已校验。下一步运行 ./brain build。")


if __name__ == "__main__":
    install()
