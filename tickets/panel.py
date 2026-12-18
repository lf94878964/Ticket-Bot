from __future__ import annotations

import discord

from core.store import kind_group
from core.ui import btn, route, say, view



def panel_message(bot) -> dict:
    t = bot.texts
    embed=discord.Embed(title=t.t("panel.title"), description=t.t("panel.body"), color=0x5865F2)
    embed.set_thumbnail(url=t.t("panel.thumbnail")),
    return dict(
        embed=embed,
        view=view(
            btn(bot, "panel:appeal", "panel.btn_appeal", "panel_appeal", "danger"),
            btn(bot, "panel:comp", "panel.btn_comp", "panel_comp", "success"),
            btn(bot, "panel:partner", "panel.btn_partner", "panel_partner", "primary"),
            btn(bot, "panel:other", "panel.btn_other", "panel_other", "secondary"),
        ),
    )


async def publish(bot, force: bool) -> None:
    """force=False：優先更新原本那則，避免每次重啟洗版。"""
    channel = await bot.channel_of(bot.cfg.panel)
    body = panel_message(bot)
    if not force and bot.store.panel_message_id:
        try:
            await channel.get_partial_message(bot.store.panel_message_id).edit(**body)
            return
        except discord.NotFound:
            pass
    sent = await channel.send(**body)
    bot.store.set_panel_message(sent.id)


def blocked_reason(bot, user: int, kind: str) -> str | None:
    """停權與開單數量檢查；不通過時回傳要顯示的訊息。"""
    if s := bot.store.suspended.get(user):
        return bot.texts.f("common.suspended", reason=s["reason"])
    open_ = bot.store.find(lambda t: t.opener_id == user and kind_group(t.kind) == kind_group(kind) and t.status != "closed")
    if len(open_) >= bot.cfg.max_open_per_type:
        return bot.texts.f("common.too_many", threads=" ".join(f"<#{t.thread_id}>" for t in open_))
    return None


@route("panel")
async def clicked(bot, it: discord.Interaction, which: str) -> None:
    kind = {"appeal": "appeal", "comp": "comp", "partner": "partner"}.get(which, "other")
    if msg := blocked_reason(bot, it.user.id, kind):
        return await say(it, msg)
    from . import appeal, compensation, other, partnership
    await {"appeal": appeal.start, "comp": compensation.start, "partner": partnership.start}.get(which, other.start)(bot, it)
