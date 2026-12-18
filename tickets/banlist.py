"""停權清單查詢與申訴資格判定。"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

import aiohttp

from core.util import TZ, appeal_deadline, now


@dataclass
class Ban:
    reason: str
    punished_at: int


def _id_of(v):
    try:
        return int(str(v).strip())
    except (TypeError, ValueError):
        return None


def _time_of(v) -> int | None:
    """接受秒、毫秒、數字字串、RFC3339 或 "YYYY-MM-DD HH:MM:SS" (視為 UTC+8)。"""
    try:
        n = float(v)
        return int(n / 1000 if n > 1e11 else n)
    except (TypeError, ValueError):
        pass
    if not isinstance(v, str):
        return None
    s = v.strip()
    try:
        parsed = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return _naive(s)
    return int((parsed if parsed.tzinfo else parsed.replace(tzinfo=TZ)).timestamp())


def _naive(s: str) -> int | None:
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S.%f", "%Y-%m-%dT%H:%M:%S"):
        try:
            return int(datetime.strptime(s, fmt).replace(tzinfo=TZ).timestamp())
        except ValueError:
            continue
    return None


def find_ban(doc: dict, user: int) -> Ban | None:
    """bans 可以是陣列，也可以是以 user_id 為 key 的物件。多筆取最新一筆。"""
    bans = doc.get("bans")
    if isinstance(bans, list):
        records = [r for r in bans if isinstance(r, dict) and _id_of(r.get("user_id")) == user]
    elif isinstance(bans, dict):
        records = [r for k, r in bans.items() if isinstance(r, dict) and (_id_of(r.get("user_id")) or _id_of(k)) == user]
    else:
        raise ValueError("回應缺少 bans 欄位或格式無法辨識")
    found = []
    for r in records:
        at = _time_of(r.get("punished_at"))
        if at is None:  # 查到本人紀錄但時間讀不懂時要回報錯誤，不能當成沒有紀錄
            raise ValueError("punished_at 格式無法辨識")
        found.append(Ban(str(r.get("reason") or "未提供"), at))
    return max(found, key=lambda b: b.punished_at) if found else None


def judge(blocked_keywords: list[str], window_days: int, ban: Ban | None, at: int):
    """回傳 (狀態, ban, 期限)。狀態：none / blocked / expired / eligible"""
    if ban is None:
        return "none", None, None
    deadline = appeal_deadline(ban.punished_at, window_days)
    compact = "".join(ban.reason.split())
    if any(k in compact for k in blocked_keywords):
        return "blocked", ban, deadline
    return ("expired" if at >= deadline else "eligible"), ban, deadline


async def check(bot, user: int):
    async with bot.session.get(bot.cfg.ban_url, timeout=aiohttp.ClientTimeout(total=10)) as res:
        res.raise_for_status()
        doc = await res.json(content_type=None)
    return judge(bot.cfg.blocked_keywords, bot.cfg.window_days, find_ban(doc, user), now())
