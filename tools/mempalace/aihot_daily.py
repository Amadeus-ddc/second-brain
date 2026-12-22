"""Dated public AIHOT reports. No vault data, actor ID, credentials or cookies are sent."""

import datetime as dt
import gzip
import json
import re
import time
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from local_answers import LOCAL
from morning import parse_day

LIMIT = 4 * 1024 * 1024


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def fetch(day):
    parse_day(day)
    request = Request(
        f"https://aihot.news/api/v1/dailies/{day}",
        headers={
            "User-Agent": "aihot-api/2.0.0",
            "Accept": "application/json",
            "Accept-Encoding": "gzip",
        },
    )
    for attempt in range(2):
        try:
            with build_opener(NoRedirect).open(request, timeout=20) as response:
                if (
                    response.status != 200
                    or response.headers.get_content_type() != "application/json"
                ):
                    raise ValueError("AIHOT 返回格式异常，未写入。")
                if response.headers.get("Content-Encoding", "").lower() == "gzip":
                    with gzip.GzipFile(fileobj=response) as gz:
                        raw = gz.read(LIMIT + 1)
                else:
                    raw = response.read(LIMIT + 1)
                if len(raw) > LIMIT:
                    raise ValueError("AIHOT 返回内容过大，未写入。")
                data = json.loads(raw.decode("utf-8"))
                if data is None:
                    raise ValueError("AIHOT 返回格式异常，未写入。")
                return data
        except HTTPError as error:
            error.close()
            if error.code == 404:
                return None
            if error.code == 429:
                delay = error.headers.get("Retry-After", "")
                hint = f"{int(delay)} 秒后" if re.fullmatch(r"[0-9]{1,8}", delay) else "稍后"
                raise ValueError(f"AIHOT 请求受限，请{hint}再试。") from None
            if error.code < 500 or attempt:
                raise ValueError(f"AIHOT 请求失败（HTTP {error.code}），未写入。") from None
        except (URLError, TimeoutError, HTTPException, EOFError, OSError):
            if attempt:
                raise ValueError("暂时无法读取 AIHOT，请稍后重试。") from None
        except (json.JSONDecodeError, UnicodeError):
            raise ValueError("AIHOT 未返回有效的 JSON，未写入。") from None
        time.sleep(3)


def _text(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError
    # Keep untrusted strings in text fields, build all Markdown links ourselves.
    return " ".join(value.split()).translate(str.maketrans("[]<>", "［］＜＞"))


def _local_time(stamp):
    # Python 3.10 does not accept a terminal Z in fromisoformat.
    if stamp.endswith("Z"):
        stamp = stamp[:-1] + "+00:00"
    value = dt.datetime.fromisoformat(stamp)
    if not value.tzinfo:
        raise ValueError
    return value.astimezone(LOCAL)


def render(data, day):
    """Return a local reading copy and unique count, including valid quiet days."""
    try:
        report = data["report"]
        if data["schemaVersion"] != 1 or report["date"] != day:
            raise ValueError
        start, end = (_local_time(report[k]) for k in ("windowStart", "windowEnd"))
        if start >= end:
            raise ValueError
        lines = [
            f"# AIHOT 日报 · {day}",
            (
                f"来源 [AIHOT](https://aihot.news/daily/{day}) · 北京时间 "
                f"{start:%Y-%m-%d %H:%M} 至 {end:%Y-%m-%d %H:%M}"
            ),
        ]
        lead = report["lead"]
        if lead:
            lines.extend([_text(lead["title"]), _text(lead["leadParagraph"])])
        sections = report["sections"]
        if not isinstance(sections, list):
            raise TypeError
        groups = [("要闻", report.get("highlights", []))]
        groups.extend((_text(s["label"]), s["items"]) for s in sections)
        groups.append(("快讯", report["flashes"]))
        seen = set()
        for label, items in groups:
            if not isinstance(items, list):
                raise TypeError
            entries = []
            for item in items:
                title = _text(item["title"])
                link = item["links"]["aihot"]
                if link is not None and not re.fullmatch(r"https://aihot\.news/items/[\w-]+", link):
                    raise ValueError
                key = link or title
                if key in seen:
                    continue
                seen.add(key)
                source = _text(item["source"]["name"])
                headline = f"[{title}]({link})" if link else title
                if item.get("publishedAt"):
                    source += f" · {_local_time(item['publishedAt']):%m-%d %H:%M}"
                entries.append(f"{len(seen)}. **{headline}**  \n出处 · {source}")
                if item.get("summary"):
                    entries.append(_text(item["summary"]))
            if entries:
                lines.extend([f"## {label}", *entries])
        if not seen:
            lines.append("本期没有新增条目。")
        text = "\n\n".join(lines) + "\n"
        if len(text.encode()) > LIMIT:
            raise ValueError
        return text, len(seen)
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
        raise ValueError("AIHOT 日期或内容不符合预期，未写入。") from None
