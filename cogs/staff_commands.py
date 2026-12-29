"""/客服 與 /客服管理"""
from __future__ import annotations

import discord
from discord import app_commands
from discord.ext import commands

from core.perms import Level
from core.ui import roles_of
from core.util import truncate

from . import actions
from .actions import Ctx


async def go(bot, it: discord.Interaction, action: str, **kw) -> None:
    await it.response.defer(ephemeral=True)
    ctx = Ctx(it.user.id, roles_of(it.user), it.channel_id)
    text, after = await actions.run(bot, ctx, action, **kw)
    await it.edit_original_response(content=truncate(text, 2000))
    if after:
        await after()


def _choices(bot, it, names, current: str) -> list[app_commands.Choice[str]]:
    if not bot.allowed_it(it, "send"):
        return []
    return [app_commands.Choice(name=n[:100], value=n[:100]) for n in names if current.lower() in n.lower()][:25]


class SupportGroup(commands.GroupCog, group_name="客服", group_description="客服單操作"):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(name="認領", description="接手目前的客服單")
    async def claim(self, it: discord.Interaction): await go(self.bot, it, "claim")

    @app_commands.command(name="資訊", description="查看目前客服單")
    async def info(self, it: discord.Interaction): await go(self.bot, it, "info")

    @app_commands.command(name="發送", description="以客服身分發送訊息")
    @app_commands.rename(text="內容")
    async def send(self, it: discord.Interaction, text: str): await go(self.bot, it, "send", text=text)

    @app_commands.command(name="範本", description="發送罐頭回覆 (不填名稱列出全部)")
    @app_commands.rename(name="名稱")
    async def reply(self, it: discord.Interaction, name: str | None = None):
        if name:
            await go(self.bot, it, "reply", name=name)
        else:
            await go(self.bot, it, "reply_list")

    @reply.autocomplete("name")
    async def reply_names(self, it: discord.Interaction, current: str):
        return _choices(self.bot, it, actions.reply_titles(self.bot), current)

    @app_commands.command(name="加入", description="將成員加入客服單")
    @app_commands.rename(member="成員")
    async def add(self, it: discord.Interaction, member: discord.Member): await go(self.bot, it, "add", user=member.id)

    @app_commands.command(name="移除", description="將成員移出客服單")
    @app_commands.rename(member="成員")
    async def remove(self, it: discord.Interaction, member: discord.Member): await go(self.bot, it, "remove", user=member.id)

    @app_commands.command(name="交接", description="交接給另一位客服")
    @app_commands.rename(member="客服")
    async def transfer(self, it: discord.Interaction, member: discord.Member): await go(self.bot, it, "transfer", user=member.id)

    @app_commands.command(name="關閉", description="關閉客服單 (不填原因會出現確認按鈕)")
    @app_commands.rename(reason="原因")
    async def close(self, it: discord.Interaction, reason: str | None = None): await go(self.bot, it, "close", reason=reason)


class AdminGroup(commands.GroupCog, group_name="客服管理", group_description="客服系統後台"):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(name="面板", description="重新發送開單面板")
    async def panel(self, it: discord.Interaction): await go(self.bot, it, "panel")

    @app_commands.command(name="紀錄", description="查詢成員的客服單")
    @app_commands.rename(member="成員")
    async def history(self, it: discord.Interaction, member: discord.User): await go(self.bot, it, "history", user=member.id)

    @app_commands.command(name="停權", description="禁止成員使用客服單")
    @app_commands.rename(member="成員", reason="原因")
    async def suspend(self, it: discord.Interaction, member: discord.User, reason: str = ""):
        await go(self.bot, it, "suspend", user=member.id, reason=reason)

    @app_commands.command(name="解除停權", description="解除客服停權")
    @app_commands.rename(member="成員")
    async def unsuspend(self, it: discord.Interaction, member: discord.User): await go(self.bot, it, "unsuspend", user=member.id)

    @app_commands.command(name="人員新增", description="新增管理員或客服")
    @app_commands.rename(member="成員", level="級別")
    @app_commands.choices(level=[app_commands.Choice(name="管理員", value="admin"), app_commands.Choice(name="客服", value="support")])
    async def staff_add(self, it: discord.Interaction, member: discord.User, level: app_commands.Choice[str]):
        await go(self.bot, it, "staff_add", user=member.id, level=Level.ADMIN if level.value == "admin" else Level.SUPPORT)

    @app_commands.command(name="人員移除", description="移除管理員或客服")
    @app_commands.rename(member="成員")
    async def staff_remove(self, it: discord.Interaction, member: discord.User): await go(self.bot, it, "staff_remove", user=member.id)

    @app_commands.command(name="人員列表", description="列出人員")
    async def staff_list(self, it: discord.Interaction): await go(self.bot, it, "staff_list")

    @app_commands.command(name="統計", description="客服單統計報表")
    @app_commands.rename(days="天數")
    async def stats(self, it: discord.Interaction, days: app_commands.Range[int, 1, 3650] = 7):
        await go(self.bot, it, "stats", days=days)

    @app_commands.command(name="範本新增", description="新增或修改自訂罐頭回覆")
    @app_commands.rename(name="名稱", text="內容")
    async def reply_add(self, it: discord.Interaction, name: app_commands.Range[str, 1, 50], text: str):
        await go(self.bot, it, "reply_add", name=name, text=text)

    @app_commands.command(name="範本刪除", description="刪除自訂罐頭回覆")
    @app_commands.rename(name="名稱")
    async def reply_remove(self, it: discord.Interaction, name: str):
        await go(self.bot, it, "reply_remove", name=name)

    @reply_remove.autocomplete("name")
    async def custom_names(self, it: discord.Interaction, current: str):
        return _choices(self.bot, it, self.bot.store.replies, current)

    @app_commands.command(name="重載", description="重新載入文字檔、權限、起始編號")
    async def reload(self, it: discord.Interaction): await go(self.bot, it, "reload")


async def setup(bot) -> None:
    guild = discord.Object(bot.guild_id)
    await bot.add_cog(SupportGroup(bot), guild=guild)
    await bot.add_cog(AdminGroup(bot), guild=guild)
