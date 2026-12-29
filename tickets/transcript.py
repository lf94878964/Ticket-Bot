"""對話紀錄：優先用 chat_exporter (版面接近 Discord)，失敗時用簡易版。"""
from __future__ import annotations

import base64
import html as htmllib
import logging

import discord

from core.store import Ticket
from core.util import safe_filename

log = logging.getLogger(__name__)
MAX_INLINE_BYTES = 6 * 1024 * 1024  # 內嵌附件總量上限，避免紀錄檔超過上傳限制


async def save_files(bot, t: Ticket, message) -> None:
    """討論串裡別人上傳的附件另存到 data/。收到訊息時存一次，關單時再補漏。"""
    if message.author.id == bot.user.id or not message.attachments:
        return  # 機器人自己貼的是開單附件，開單時已經存過
    folder = bot.store.ticket_dir(t.id) / "attachments" / "thread"
    folder.mkdir(parents=True, exist_ok=True)
    for a in message.attachments:
        path = folder / f"{a.id}_{safe_filename(a.filename)}"
        if path.exists():
            continue
        part = path.with_name(path.name + ".part")  # 下載到一半中斷不會被當成已完成
        try:
            part.write_bytes(await a.read())
            part.replace(path)
        except (discord.HTTPException, OSError) as e:
            log.warning("%s 附件備份失敗 %s: %s", t.id, a.filename, e)


async def export(bot, t: Ticket) -> bytes:
    thread = await bot.channel_of(t.thread_id)
    messages = [m async for m in thread.history(limit=None, oldest_first=True)]
    for m in messages:
        await save_files(bot, t, m)
    try:
        page = await _chat_exporter(bot, thread, messages)
    except Exception:
        log.exception("chat_exporter 匯出失敗，改用簡易版")
        page = _plain(t, messages)
    data = page.encode("utf-8")
    folder = bot.store.ticket_dir(t.id)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "transcript.html").write_bytes(data)
    return data


async def _chat_exporter(bot, thread, messages) -> str:
    import chat_exporter
    page = await chat_exporter.raw_export(
        channel=thread, messages=messages, tz_info="Asia/Taipei", military_time=True,
        guild=thread.guild, bot=bot, support_dev=False, raise_exceptions=True,
    )
    if not page:
        raise RuntimeError("chat_exporter 沒有產生內容")
    return await _inline_attachments(messages, page)


async def _inline_attachments(messages, page: str) -> str:
    """Discord CDN 連結會過期，附件改成內嵌。"""
    used = 0
    for m in messages:
        for a in m.attachments:
            if used + a.size > MAX_INLINE_BYTES:
                continue
            try:
                data = await a.read()
            except discord.HTTPException:
                continue
            used += len(data)
            mime = (a.content_type or "application/octet-stream").split(";")[0]
            uri = f"data:{mime};base64,{base64.b64encode(data).decode()}"
            page = page.replace(a.url, uri).replace(a.url.replace("&", "&amp;"), uri)
    return page


def _plain(t: Ticket, messages) -> str:
    esc = htmllib.escape
    out = [f'<!doctype html><meta charset="utf-8"><title>{esc(t.id)}</title><h1>{esc(t.id)}</h1>']
    for m in messages:
        text = m.content + "".join(f"\n{e.description or ''}" for e in m.embeds)
        text += "".join(f"\n[附件] {a.filename}" for a in m.attachments)
        out.append(f'<p><b>{esc(m.author.name)}</b> <small>{m.created_at.isoformat()}</small><br>'
                   f'<span style="white-space:pre-wrap">{esc(text)}</span></p>')
    return "".join(out)
