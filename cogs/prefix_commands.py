"""後台前綴指令。指定頻道與其討論串、客服單討論串可省略前綴。"""
from __future__ import annotations

import logging
import re

import discord
from discord.ext import commands

from core.perms import Level
from core.ui import roles_of
from core.util import truncate

from . import actions
from .actions import Ctx

log = logging.getLogger(__name__)

HELP = """\
`panel` 重新發送開單面板
`reload` 重新載入文字檔、權限、起始編號
`claim` 認領　`info` 資訊　`send <內容>` 以客服身分發送
`add <@人>`　`remove <@人>`　`transfer <@客服>`
`close [原因]` 關單
`tpl [名稱]` 罐頭回覆 (不填列出全部)　`tpl add <名稱> <內容>`　`tpl remove <名稱>`
`stats [天數]` 統計報表
`history <@人>`　`suspend <@人> [原因]`　`unsuspend <@人>`
`staff add <@人> <admin|support>`　`staff remove <@人>`　`staff list`"""


class UserId(commands.Converter):
    async def convert(self, ctx, argument: str) -> int:
        m = re.fullmatch(r"<@!?(\d+)>|(\d{5,})", argument.strip())
        if not m:
            raise commands.BadArgument("需要使用者提及或 ID")
        return int(m.group(1) or m.group(2))


class PrefixCommands(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        bot.add_check(self._check)

    def cog_unload(self):
        self.bot.remove_check(self._check)

    async def _check(self, ctx: commands.Context) -> bool:
        if ctx.guild is None:
            return False
        return self.bot.level(ctx.author.id, roles_of(ctx.author)) >= self.bot.perms.prefix_min_level

    async def _go(self, ctx: commands.Context, action: str, **kw) -> None:
        c = Ctx(ctx.author.id, roles_of(ctx.author), ctx.channel.id)
        text, after = await actions.run(self.bot, c, action, **kw)
        try:
            await ctx.reply(truncate(text, 2000), mention_author=False)
        except discord.HTTPException:
            pass
        if after:
            await after()

    @commands.command(name="help")
    async def help_(self, ctx):
        await ctx.reply(HELP, mention_author=False)

    @commands.command(name="panel")
    async def panel(self, ctx): await self._go(ctx, "panel")

    @commands.command(name="reload")
    async def reload(self, ctx): await self._go(ctx, "reload")

    @commands.command(name="claim")
    async def claim(self, ctx): await self._go(ctx, "claim")

    @commands.command(name="info")
    async def info(self, ctx): await self._go(ctx, "info")

    @commands.command(name="send")
    async def send(self, ctx, *, text: str): await self._go(ctx, "send", text=text)

    @commands.command(name="add")
    async def add(self, ctx, user: UserId): await self._go(ctx, "add", user=user)

    @commands.command(name="remove")
    async def remove(self, ctx, user: UserId): await self._go(ctx, "remove", user=user)

    @commands.command(name="transfer")
    async def transfer(self, ctx, user: UserId): await self._go(ctx, "transfer", user=user)

    @commands.command(name="close")
    async def close(self, ctx, *, reason: str = ""): await self._go(ctx, "close", reason=reason.strip() or None)

    @commands.command(name="history")
    async def history(self, ctx, user: UserId): await self._go(ctx, "history", user=user)

    @commands.command(name="suspend")
    async def suspend(self, ctx, user: UserId, *, reason: str = ""): await self._go(ctx, "suspend", user=user, reason=reason)

    @commands.command(name="unsuspend")
    async def unsuspend(self, ctx, user: UserId): await self._go(ctx, "unsuspend", user=user)

    @commands.command(name="stats")
    async def stats(self, ctx, days: int = 7): await self._go(ctx, "stats", days=days)

    @commands.group(name="tpl", invoke_without_command=True)
    async def tpl(self, ctx, *, name: str = ""):
        if name.strip():
            await self._go(ctx, "reply", name=name.strip())
        else:
            await self._go(ctx, "reply_list")

    @tpl.command(name="add")
    async def tpl_add(self, ctx, name: str, *, text: str): await self._go(ctx, "reply_add", name=name, text=text)

    @tpl.command(name="remove")
    async def tpl_remove(self, ctx, *, name: str): await self._go(ctx, "reply_remove", name=name.strip())

    @commands.group(name="staff", invoke_without_command=True)
    async def staff(self, ctx):
        await ctx.reply(HELP, mention_author=False)

    @staff.command(name="list")
    async def staff_list(self, ctx): await self._go(ctx, "staff_list")

    @staff.command(name="remove")
    async def staff_remove(self, ctx, user: UserId): await self._go(ctx, "staff_remove", user=user)

    @staff.command(name="add")
    async def staff_add(self, ctx, user: UserId, level: str):
        lv = {"admin": Level.ADMIN, "support": Level.SUPPORT}.get(level.lower())
        if lv is None:
            raise commands.BadArgument("級別只能是 admin 或 support")
        await self._go(ctx, "staff_add", user=user, level=lv)

    async def cog_command_error(self, ctx: commands.Context, error: Exception) -> None:
        error = getattr(error, "original", error)
        if ctx.prefix == "":  # 免前綴頻道裡一般聊天剛好符合指令字，保持沉默
            return
        if isinstance(error, commands.CheckFailure):
            await ctx.reply(self.bot.texts.t("common.no_permission"), mention_author=False)
        elif isinstance(error, (commands.BadArgument, commands.MissingRequiredArgument)):
            await ctx.reply(HELP, mention_author=False)
        else:
            log.error("指令失敗", exc_info=error)
            await ctx.reply(self.bot.texts.t("common.error"), mention_author=False)


async def setup(bot) -> None:
    await bot.add_cog(PrefixCommands(bot))
