# src/utils.py
"""通用工具：域名提取、标题归一化、IO、带重试的 JSON 拉取。"""
from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlparse, quote

from config import UA, DATA, HTTP_TIMEOUT

_OPENCC = None
_OPENCC_TRIED = False


def extract_domain(url: str | None) -> str | None:
    """从 url（可省略 scheme）里取小写 hostname。"""
    if not url:
        return None
    url = url.strip()
    parsed = urlparse(url if "://" in url else f"https://{url}")
    host = (parsed.hostname or "").lower().strip(".")
    return host or None


def _to_simplified(text: str) -> str:
    global _OPENCC, _OPENCC_TRIED
    if not _OPENCC_TRIED:
        _OPENCC_TRIED = True
        try:
            from opencc import OpenCC
            _OPENCC = OpenCC("t2s")
        except Exception:
            _OPENCC = None
    if _OPENCC is None:
        return text
    try:
        return _OPENCC.convert(text)
    except Exception:
        return text


_SEASON_RE = re.compile(r"(第[一二三四五六七八九十百零\d]+[季集部]|S\d{1,2}E\d{1,3}|S\d{1,2})", re.I)
_NON_WORD_RE = re.compile(r"[^\w\u4e00-\u9fff]")


def normalize_title(title: str | None) -> str:
    """去掉季集后缀、标点、空格，繁转简后转小写。用作跨源聚合键的一半。"""
    if not title:
        return ""
    t = _SEASON_RE.sub("", str(title))
    t = _NON_WORD_RE.sub("", t)
    t = _to_simplified(t)
    return t.lower()


def load_json(path) -> dict | list:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def dump_json(obj, path, indent: int = 2) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=indent)
    tmp.replace(path)
    return path


def now_iso() -> str:
    """UTC 秒级 ISO8601，带 Z。"""
    import datetime
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def http_get(url: str, timeout: float = HTTP_TIMEOUT, retries: int = 2) -> bytes:
    """带 UA 和重试的 GET，返回原始 bytes。失败抛最后一次异常。"""
    # URL 里可能有未编码的中文（例如 raw.githubusercontent 上的「多仓订阅.json」）
    target = quote(url, safe=":/?&=#%[]@!$'()*+,;~-._")
    last: Exception | None = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(target, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            # 4xx 重试没意义（除非 429）
            if 400 <= e.code < 500 and e.code != 429:
                raise
            last = e
        except Exception as e:  # noqa: BLE001 - 网络异常种类多，统一重试
            last = e
        if attempt < retries:
            time.sleep(1.0 + attempt)
    assert last is not None
    raise last


def get_json(url: str, timeout: float = HTTP_TIMEOUT, retries: int = 2):
    raw = http_get(url, timeout=timeout, retries=retries)
    return json.loads(raw.decode("utf-8", "replace"))


def cache_path(name: str) -> Path:
    return DATA / f"{name}.json"


def get_json_cached(name: str, url: str, max_age_hours: float = 6.0, force: bool = False):
    """网络拉取 + 本地缓存。离线或上游挂掉时自动回落到缓存。"""
    path = cache_path(name)
    if not force and path.exists():
        age = (time.time() - path.stat().st_mtime) / 3600.0
        if age <= max_age_hours:
            try:
                return load_json(path)
            except Exception:
                pass
    try:
        data = get_json(url)
        dump_json(data, path)
        return data
    except Exception:
        if path.exists():
            return load_json(path)
        raise


def ensure_list(value) -> list:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    return [value]