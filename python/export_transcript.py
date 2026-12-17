"""用 chat_exporter 把討論串匯出成 HTML。只使用 REST，不連 gateway。

用法: python export_transcript.py <channel_id> <guild_id> <輸出檔>
環境變數: DISCORD_TOKEN；DISCORD_API_BASE (僅測試用)
"""
from __future__ import annotations

import asyncio
import base64
import os
import sys

import chat_exporter
import discord

MAX_INLINE_BYTES = 6 * 1024 * 1024  # 內嵌附件總量上限，避免紀錄檔超過上傳限制


async def inline_attachments(messages, html: str) -> str:
    """把附件改成 data URI：Discord CDN 連結會過期。"""
    used = 0
    for msg in messages:
        for att in msg.attachments:
            if used + att.size > MAX_INLINE_BYTES:
                continue
            try:
                data = await att.read()
            except discord.HTTPException:
                continue
            used += len(data)
            mime = (att.content_type or "application/octet-stream").split(";")[0]
            uri = f"data:{mime};base64,{base64.b64encode(data).decode()}"
            html = html.replace(att.url, uri)
            html = html.replace(att.url.replace("&", "&amp;"), uri)
    return html


async def main(channel_id: int, guild_id: int, out: str) -> None:
    api_base = os.getenv("DISCORD_API_BASE")
    if api_base:
        discord.http.Route.BASE = api_base
    client = discord.Client(intents=discord.Intents.none())
    async with client:
        await client.login(os.environ["DISCORD_TOKEN"])
        guild = await client.fetch_guild(guild_id)
        channel = await client.fetch_channel(channel_id)
        messages = [m async for m in channel.history(limit=None, oldest_first=True)]
        html = await chat_exporter.raw_export(
            channel=channel,
            messages=messages,
            guild=guild,
            bot=client,
            tz_info="Asia/Taipei",
            military_time=True,
            support_dev=False,
            raise_exceptions=True,
        )
        if not html:
            raise RuntimeError("chat_exporter 沒有產生內容")
        html = await inline_attachments(messages, html)
    with open(out, "w", encoding="utf-8") as f:
        f.write(html)


if __name__ == "__main__":
    asyncio.run(main(int(sys.argv[1]), int(sys.argv[2]), sys.argv[3]))
