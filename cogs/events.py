from __future__ import annotations

import logging

import discord
from discord.ext import commands

from core.perms import Level
from core.ui import roles_of
from core.util import now
from tickets import approve, followup, leave, transcript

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
        if message.guild is None:
            return
        ticket = self.bot.store.by_thread(message.channel.id)
        if ticket is None:
            return
        self._mark_response(ticket, message)
        await self._safe(transcript.save_files(self.bot, ticket, message))
        await self._safe(approve.main_bot_message(self.bot, message))
        if not message.author.bot:
            await self._safe(followup.opener_message(self.bot, message))

    def _mark_response(self, ticket, message) -> None:
        """記錄客服第一次回覆時間 (統計用)。"""
        author = message.author
        if (ticket.first_response_at or ticket.status != "open" or author.bot or author.id == ticket.opener_id
                or self.bot.level(author.id, roles_of(author)) < Level.SUPPORT):
            return
        # 前綴指令 (claim、info…) 不算回覆
        words = message.content.removeprefix(self.bot.cfg.prefix).split()
        if words and self.bot.get_command(words[0]):
            return
        self.bot.store.update(ticket.id, lambda x: setattr(x, "first_response_at", now()))

    @staticmethod
    async def _safe(coro) -> None:
        try:
            await coro
        except Exception:
            log.exception("事件處理失敗")


async def setup(bot) -> None:
    await bot.add_cog(Events(bot))
