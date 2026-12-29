from __future__ import annotations

import discord

from core.store import kind_group
from core.ui import btn, btn_text, route, say, view


def panel_message(bot, t=None) -> dict:
    """t 有值代表某使用者自己看的翻譯版面板 (私密)；否則是公開面板。"""
    public = t is None
    t = t or bot.texts
    embed = discord.Embed(title=t.t("panel.title"), description=t.t("panel.body"), color=0x5865F2)
    embed.set_thumbnail(url=bot.texts.t("panel.thumbnail"))
    buttons = [
        btn(bot, "panel:appeal", "panel.btn_appeal", "panel_appeal", "danger", t),
        btn(bot, "panel:comp", "panel.btn_comp", "panel_comp", "success", t),
        btn(bot, "panel:partner", "panel.btn_partner", "panel_partner", "primary", t),
        btn(bot, "panel:other", "panel.btn_other", "panel_other", "secondary", t),
    ]
    if public:
        buttons.append(btn_text(bot, "lang:panel", "🌐 Language / 语言 / 言語"))
    return dict(embed=embed, view=view(*buttons))


@route("lang")
async def translated(bot, it: discord.Interaction, _: str) -> None:
    await say(it, **panel_message(bot, bot.texts.of(it)))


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


def blocked_reason(bot, user: int, kind: str, t=None) -> str | None:
    """停權與開單數量檢查；不通過時回傳要顯示的訊息。"""
    t = t or bot.texts
    if s := bot.store.suspended.get(user):
        return t.f("common.suspended", reason=s["reason"])
    group = kind_group(kind)
    open_ = bot.store.find(lambda x: x.opener_id == user and kind_group(x.kind) == group and x.status != "closed")
    if len(open_) + bot.store.creating.get((user, group), 0) >= bot.cfg.max_open_per_type:
        if not open_:
            return t.t("common.creating")
        return t.f("common.too_many", threads=" ".join(f"<#{x.thread_id}>" for x in open_))
    return None


@route("panel")
async def clicked(bot, it: discord.Interaction, which: str) -> None:
    kind = {"appeal": "appeal", "comp": "comp", "partner": "partner"}.get(which, "other")
    if msg := blocked_reason(bot, it.user.id, kind, bot.texts.of(it)):
        return await say(it, msg)
    from . import appeal, compensation, other, partnership
    await {"appeal": appeal.start, "comp": compensation.start, "partner": partnership.start}.get(which, other.start)(bot, it)
