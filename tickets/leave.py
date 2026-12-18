"""開單期間開單者退出伺服器的處理。"""
from __future__ import annotations

import logging

import discord

from core.ui import btn, view

log = logging.getLogger(__name__)


async def member_left(bot, guild_id: int, user_id: int) -> None:
    for t in bot.store.find(lambda t: t.opener_id == user_id and t.guild_id == guild_id and t.status == "open"):
        def mark(x):  # 先標記再發送，避免事件重複時洗版
            if x.left_notified:
                return False
            x.left_notified = True
            x.log_action(user_id, "退出伺服器")
        if bot.store.update(t.id, mark) is None:
            continue
        try:
            thread = await bot.channel_of(t.thread_id)
            await thread.send(bot.texts.f("ticket.left_notice", user=user_id), view=view(
                btn(bot, f"lclose:{t.id}", "ticket.btn_left_close", "left_close"),
                btn(bot, f"lban:{t.id}", "ticket.btn_left_ban", "left_ban", "danger"),
            ))
        except Exception:
            bot.store.update(t.id, lambda x: setattr(x, "left_notified", False))
            raise


async def reconcile(bot) -> None:
    """機器人離線期間退群的人，啟動時補查。"""
    for t in bot.store.find(lambda t: t.status == "open" and not t.left_notified):
        try:
            if await bot.roles_in_guild(t.guild_id, t.opener_id) is None:
                await member_left(bot, t.guild_id, t.opener_id)
        except Exception:
            log.exception("退群補查失敗: %s", t.id)
