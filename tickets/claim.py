"""認領：討論串按鈕與指令共用。"""
from __future__ import annotations

import discord

from core.ui import route, say

from . import backend


async def claim(bot, tid: str, user: int) -> str:
    """回傳給操作者看的文字。"""
    t = bot.store.get(tid)
    if t is None or t.status != "open":
        return bot.texts.t("ticket.already_closed")

    def apply(x):  # 原子操作：兩人同時按只有一人成功
        if x.status != "open" or x.assignee:
            return False
        x.assignee = user
        x.log_action(user, "認領")
    updated = bot.store.update(tid, apply)
    if updated is None:
        return f"此單已由 <@{bot.store.get(tid).assignee}> 負責，如需更換請用交接。"
    thread = await bot.channel_of(updated.thread_id)
    await thread.add_user(discord.Object(user))
    await thread.send(bot.texts.of(updated.lang).f("ticket.claimed", user=user))
    try:
        await backend.sync(bot, tid)
    except Exception:
        pass
    return "已認領。"


@route("claim")
async def clicked(bot, it: discord.Interaction, tid: str) -> None:
    if not bot.allowed_it(it, "claim"):
        return await say(it, bot.texts.of(it).t("common.no_permission"))
    await it.response.defer(ephemeral=True, thinking=True)
    await it.edit_original_response(content=await claim(bot, tid, it.user.id))
