from __future__ import annotations

import logging

import discord
from discord.ext import commands

from core.util import now
from tickets import approve, followup, leave

log = logging.getLogger(__name__)


class Events(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @commands.Cog.listener()
    async def on_raw_member_remove(self, payload: discord.RawMemberRemoveEvent) -> None:
        await self._safe(leave.member_left(self.bot, payload.guild_id, payload.user.id))

    @commands.Cog.listener()
    async def on_raw_thread_delete(self, payload: discord.RawThreadDeleteEvent) -> None:
        def apply(t):
            if t.status != "open":
                return False
            t.status, t.closed_at, t.close_reason = "closed", now(), "討論串被手動刪除"
        t = self.bot.store.by_thread(payload.thread_id)
        if t:
            self.bot.store.update(t.id, apply)

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if message.guild is None or self.bot.store.by_thread(message.channel.id) is None:
            return
        await self._safe(approve.main_bot_message(self.bot, message))
        if not message.author.bot:
            await self._safe(followup.opener_message(self.bot, message))

    @staticmethod
    async def _safe(coro) -> None:
        try:
            await coro
        except Exception:
            log.exception("事件處理失敗")


async def setup(bot) -> None:
    await bot.add_cog(Events(bot))
