"""統計報表：指令查詢，以及每週一自動貼到後台。"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime

from core.store import KIND_LABEL
from core.util import TZ, now, truncate


def _duration(seconds: list[int]) -> str:
    if not seconds:
        return "無資料"
    m = int(sum(seconds) / len(seconds) // 60)
    d, m = divmod(m, 1440)
    h, m = divmod(m, 60)
    return (f"{d} 天 " if d else "") + (f"{h} 小時 " if h else "") + f"{m} 分"


def _rating(values: list[int]) -> str:
    return f"{sum(values) / len(values):.1f} ⭐ ({len(values)} 筆)" if values else "無資料"


def build(tickets: list, days: int, at: int) -> str:
    since = at - days * 86400
    opened = [t for t in tickets if since <= t.created_at <= at]
    closed = [t for t in tickets if t.closed_at and since <= t.closed_at <= at]
    pending = [t for t in tickets if t.status != "closed"]
    kinds = Counter(t.kind for t in opened)
    lines = [
        f"**客服單統計 (近 {days} 天)**",
        f"開單：{len(opened)}　結案：{len(closed)}",
        "類型：" + ("、".join(f"{KIND_LABEL[k]} {n}" for k, n in kinds.most_common()) or "無"),
        f"目前未結案：{len(pending)} (未認領 {sum(not t.assignee for t in pending)})",
        "平均首次回覆：" + _duration([t.first_response_at - t.created_at for t in opened if t.first_response_at]),
        "平均結案時間：" + _duration([t.closed_at - t.created_at for t in closed]),
        "平均評價：" + _rating([t.rating for t in closed if t.rating]),
        f"問卷回覆：{sum(t.survey is not None for t in closed)}",
    ]
    paid = Counter()
    for t in tickets:
        c = t.compensation
        if c and c["status"] == "done" and since <= c["sent_at"] <= at:
            paid[t.currency] += c["amount"]
    if paid:
        lines.append("已發放補償：" + "、".join(f"{k} {v}" for k, v in paid.items()))
    staff = defaultdict(list)
    for t in closed:
        if t.assignee:
            staff[t.assignee].append(t)
    if staff:
        lines.append("\n**各客服 (依認領人)**")
        for uid, ts in sorted(staff.items(), key=lambda kv: -len(kv[1])):
            lines.append(f"<@{uid}>：結案 {len(ts)}，評價 {_rating([t.rating for t in ts if t.rating])}")
    return truncate("\n".join(lines), 2000)


def report(bot, days: int) -> str:
    return build(list(bot.store.tickets.values()), days, now())


async def weekly(bot) -> None:
    """每週一 09:00 後貼一次；用 ISO 週次記錄，重啟不會重貼。"""
    if not bot.cfg.weekly_report:
        return
    local = datetime.fromtimestamp(now(), TZ)
    year, week, day = local.isocalendar()
    key = f"{year}-W{week:02d}"
    if day != 1 or local.hour < 9 or bot.store.last_report == key:
        return
    channel = await bot.channel_of(bot.cfg.backend)
    await channel.send(report(bot, 7))
    bot.store.set_last_report(key)
