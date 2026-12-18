"""後台頻道的紀錄訊息：每張單一則，狀態改變時就地更新。"""
from __future__ import annotations

import io

import discord

from core.store import Ticket
from core.ui import link_btn, view
from core.util import truncate

_STATUS = {"open": "處理中", "closing": "關閉中", "closed": "已結案"}
_COMP = {"pending": "等待入帳", "done": "已入帳", "failed": "執行失敗"}


def _mention(uid) -> str:
    return f"<@{uid}>" if uid else "無"


def render(bot, t: Ticket) -> dict:
    e = discord.Embed(title=f"{t.id} {t.label}", color=0x747F8D if t.status == "closed" else 0x57F287)
    e.add_field(name="開單者", value=f"<@{t.opener_id}>\n`{t.opener_id}` {t.opener_name}")
    e.add_field(name="狀態", value=_STATUS[t.status])
    e.add_field(name="負責客服", value=_mention(t.assignee))
    e.add_field(name="開單時間", value=f"<t:{t.created_at}:f>")
    if c := t.compensation:
        e.add_field(name="補償", value=f"{c['amount']} {t.currency or '?'}\n{_COMP[c['status']]}\n批准：<@{c['approved_by']}>")
    if t.closed_at:
        e.add_field(name="關單", value=f"<t:{t.closed_at}:f>\n{_mention(t.closed_by)}")
        e.add_field(name="關單原因", value=truncate(t.close_reason or "未填寫", 1024), inline=False)
        rating = "⭐" * t.rating if t.rating else ("無法私訊開單者" if t.dm_failed else "尚未評價")
        e.add_field(name="評價", value=rating)
        e.add_field(name="事後問卷", value="已填寫 (見下方討論串)" if t.survey is not None else "尚未填寫")
    url = f"https://discord.com/channels/{t.guild_id}/{t.thread_id}"
    return {"embed": e, "view": view(link_btn(bot, url, "backend.btn_thread", "thread_link"))}


async def sync(bot, tid: str) -> None:
    t = bot.store.get(tid)
    if t is None:
        return
    channel = await bot.channel_of(bot.cfg.backend)
    body = render(bot, t)
    if t.log_message_id:
        try:
            await channel.get_partial_message(t.log_message_id).edit(**body)
            return
        except discord.NotFound:
            pass  # 被刪掉就重發
    sent = await channel.send(**body)
    bot.store.update(tid, lambda x: setattr(x, "log_message_id", sent.id))


async def post_transcript(bot, t: Ticket, data: bytes) -> None:
    channel = await bot.channel_of(bot.cfg.backend)
    ref = discord.MessageReference(message_id=t.log_message_id, channel_id=channel.id, fail_if_not_exists=False) if t.log_message_id else None
    await channel.send(f"{t.id} 對話紀錄", file=discord.File(io.BytesIO(data), filename=f"{t.id}.html"), reference=ref)


async def post_survey(bot, tid: str, text: str) -> None:
    """問卷內容原文貼到紀錄訊息底下的討論串。"""
    await sync(bot, tid)
    t = bot.store.get(tid)
    if t is None or not t.log_message_id:
        raise RuntimeError("沒有後台紀錄訊息")
    channel = await bot.channel_of(bot.cfg.backend)
    if t.log_thread_id:
        thread = await bot.channel_of(t.log_thread_id)
    else:
        thread = await channel.get_partial_message(t.log_message_id).create_thread(name=f"{tid} 事後問卷", auto_archive_duration=10080)
        bot.store.update(tid, lambda x: setattr(x, "log_thread_id", thread.id))
    for i in range(0, len(text), 2000):
        await thread.send(text[i:i + 2000])
