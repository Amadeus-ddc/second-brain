"""Optional offline Chinese retrieval. Only install-model.py makes network requests."""

from __future__ import annotations

import hashlib
import importlib.util
import os
import sqlite3
from contextlib import closing
from functools import lru_cache
from pathlib import Path

ENGINE = "BGE small zh v1.5 / ONNX int8"
MODEL = Path(__file__).resolve().parent / "models/bge-small-zh-v1.5"
REVISION = "75c43b069aac4d136ba6bc1122f995fedcfd2781"
# Published model assets are checked before loading. We do not ship the weights.
VOCABULARY_SHA256 = "48cea5d44424912a6fd1ea647bf4fe50b55ab8b1e5879c3275f80e339e8fae26"
WEIGHTS_SHA256 = "b9837c19ce154ff0726d398ee77abbc03a7faf0476c6f93016c84e531be7ebb5"
FILES = {
    "tokenizer.json": VOCABULARY_SHA256,
    "onnx/model_int8.onnx": WEIGHTS_SHA256,
}
WIDTH = 512


def asset(name):
    path = MODEL / Path(name).name
    if path.is_symlink() or not path.is_file():
        raise ValueError("未安装本机检索模型")
    if hashlib.sha256(path.read_bytes()).hexdigest() != FILES[name]:
        raise ValueError("本机模型校验失败")
    return path


def enabled():
    return os.getenv("BRAIN_SEMANTIC", "auto").lower() not in {"off", "no", "0"}


def available():
    """A cheap startup check. Model hashes are verified again by the actual encoder."""
    return (
        enabled()
        and all((MODEL / Path(name).name).is_file() for name in FILES)
        and all(importlib.util.find_spec(name) for name in ("numpy", "tokenizers", "onnxruntime"))
    )


@lru_cache(maxsize=1)
def encoder():
    if not enabled():
        raise ValueError("本机语义检索已关闭")
    tokenizer, weights = asset("tokenizer.json"), asset("onnx/model_int8.onnx")
    import numpy as np
    import onnxruntime as ort
    from tokenizers import Tokenizer

    token = Tokenizer.from_file(str(tokenizer))
    token.enable_truncation(max_length=196)
    token.enable_padding()
    options = ort.SessionOptions()
    options.intra_op_num_threads = 4
    options.inter_op_num_threads = 1
    session = ort.InferenceSession(str(weights), options, providers=["CPUExecutionProvider"])

    def embed(texts):
        batch = token.encode_batch(texts)
        inputs = {
            key: np.array([getattr(row, name) for row in batch], dtype=np.int64)
            for key, name in (
                ("input_ids", "ids"),
                ("attention_mask", "attention_mask"),
                ("token_type_ids", "type_ids"),
            )
        }
        vectors = session.run(["last_hidden_state"], inputs)[0][:, 0, :]
        norms = np.linalg.norm(vectors, axis=1, keepdims=True)
        if vectors.shape != (len(texts), WIDTH) or not np.isfinite(norms).all() or (norms <= 0).any():
            raise ValueError("本地向量输出异常")
        return (vectors / norms).astype("<f4")

    return embed


def index_vectors(db, previous, texts, passages):
    db.execute("CREATE TABLE vectors(path TEXT PRIMARY KEY, digest TEXT, data BLOB)")
    db.execute(
        "CREATE TABLE passages(path TEXT, kind TEXT, excerpt TEXT, digest TEXT, data BLOB,"
        " PRIMARY KEY(path,kind,digest))"
    )
    try:
        embed = encoder()
        old = {}
        if previous.is_file():
            try:
                with closing(sqlite3.connect(previous.as_uri() + "?mode=ro", uri=True)) as existing:
                    old = dict(existing.execute("SELECT digest, data FROM vectors"))
                    if existing.execute(
                        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='passages'"
                    ).fetchone():
                        old.update(existing.execute("SELECT digest, data FROM passages"))
            except sqlite3.Error:
                pass
        pending_text = {}

        def key(s):
            digest = hashlib.sha256((REVISION + "\0cls196\0" + s).encode()).hexdigest()
            if len(old.get(digest, b"")) != 4 * WIDTH:
                pending_text[digest] = s
            return digest

        keys = {p: key(s) for p, s in texts.items() if s}
        extras = {(p, kind, key(s)): excerpt for p, kind, s, excerpt in passages if p in keys}
        pending = list(pending_text)
        for i in range(0, len(pending), 12):
            digests = pending[i : i + 12]
            batch = embed([pending_text[k] for k in digests])
            for digest, vector in zip(digests, batch):
                old[digest] = vector.tobytes()
        rows = [(p, key, old[key]) for p, key in keys.items()]
        parts = [(p, kind, s, k, old[k]) for (p, kind, k), s in extras.items()]
    except Exception as error:
        # This optional backend must never prevent rebuilding a healthy text index.
        return {"available": False, "engine": ENGINE, "vectors": 0, "passages": 0, "error": str(error)}
    db.executemany("INSERT INTO vectors VALUES(?,?,?)", rows)
    db.executemany("INSERT INTO passages VALUES(?,?,?,?,?)", parts)
    return {
        "available": bool(rows),
        "engine": ENGINE,
        "vectors": len(rows),
        "passages": len(parts),
        "dimensions": WIDTH,
        "revision": REVISION,
        "encoded": len(pending),
    }


def similarity(db, query, status, *, include_passages=False):
    if not status.get("available"):
        return {}, {}, status
    try:
        if status.get("revision") != REVISION:
            raise ValueError("检索模型版本改变，需重建索引")
        embed = encoder()
        import numpy as np

        vector = embed([query])[0]

        def scores(rows):
            matrix = np.frombuffer(b"".join(row[-1] for row in rows), dtype="<f4").reshape(
                len(rows), WIDTH
            )
            return matrix @ vector

        rows = db.execute("SELECT path,data FROM vectors ORDER BY path").fetchall()
        primary = {r[0]: float(val) for r, val in zip(rows, scores(rows))}
        best = {}
        if include_passages and status.get("passages"):
            rows = db.execute("SELECT path,kind,excerpt,data FROM passages ORDER BY path,kind").fetchall()
            for (path, kind, excerpt, _), value in zip(rows, scores(rows)):
                group = best.setdefault(kind, {})
                if path not in group or value > group[path][0]:
                    group[path] = (float(value), excerpt)
        return primary, best, status
    except Exception as error:
        return {}, {}, {**status, "available": False, "error": str(error)}
