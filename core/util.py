from __future__ import annotations

import json
import os
import re
import time
from datetime import datetime, time as dtime, timedelta, timezone
from pathlib import Path

TZ = timezone(timedelta(hours=8))


def now() -> int:
    return int(time.time())


def appeal_deadline(punished_at: int, days: int) -> int:
    """處分日 (UTC+8) 的隔日 00:00 起算 days 天；回傳期限結束點 (不含)。"""
    local = datetime.fromtimestamp(punished_at, TZ)
    start = datetime.combine(local.date() + timedelta(days=1), dtime.min, tzinfo=TZ)
    return int((start + timedelta(days=days)).timestamp())


def write_json(path: Path, value) -> None:
    """先寫暫存檔再改名，避免中途當機留下半個 JSON。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def safe_filename(name: str) -> str:
    cleaned = re.sub(r"[^\w.\-]", "_", name).lstrip(".")[-80:]
    return cleaned or "file"


def truncate(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: max(limit - 1, 0)] + "…"
