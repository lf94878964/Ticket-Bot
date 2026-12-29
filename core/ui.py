"""元件路由：所有按鈕 custom_id 都是「動作:參數[:參數]」，由 Route 統一分派。
使用 DynamicItem，所以機器人重啟後舊訊息上的按鈕仍然有效。"""
from __future__ import annotations

import logging

import discord
from discord import ui

log = logging.getLogger(__name__)

ROUTES: dict = {}
_TEMPLATE = r"(?P<a>[a-z_]+):(?P<x>.+)"
STYLE = {"primary": discord.ButtonStyle.primary, "secondary": discord.ButtonStyle.secondary,
         "success": discord.ButtonStyle.success, "danger": discord.ButtonStyle.danger}


def route(name: str):
    """註冊處理函式：async def handler(bot, interaction, *args)"""
    def deco(fn):
        ROUTES[name] = fn
        return fn
    return deco


async def say(it: discord.Interaction, content: str | None = None, **kw) -> None:
    """私密回覆；已回應過就改用 followup。"""
    kw.setdefault("ephemeral", True)
    if it.response.is_done():
        await it.followup.send(content, **kw)
    else:
        await it.response.send_message(content, **kw)


async def _dispatch(it: discord.Interaction, cid: str) -> None:
    action, _, rest = cid.partition(":")
    handler = ROUTES.get(action)
    if handler is None:
        log.warning("沒有處理函式: %s", cid)
        return await say(it, it.client.texts.of(it).t("common.error"))
    try:
        await handler(it.client, it, *rest.split(":"))
    except Exception:
        log.exception("處理 %s 失敗", cid)
        try:
            await say(it, it.client.texts.of(it).t("common.error"))
        except discord.HTTPException:
            pass


class Route(ui.DynamicItem[ui.Button], template=_TEMPLATE):
    def __init__(self, item: ui.Button):
        super().__init__(item)

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(item)

    async def callback(self, interaction: discord.Interaction) -> None:
        await _dispatch(interaction, self.item.custom_id)


class RouteSelect(ui.DynamicItem[ui.Select], template=_TEMPLATE):
    def __init__(self, item: ui.Select):
        super().__init__(item)

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(item)

    async def callback(self, interaction: discord.Interaction) -> None:
        await _dispatch(interaction, self.item.custom_id)


def btn_text(bot, cid: str, label: str, emoji: str | None = None, style: str = "secondary") -> Route:
    return Route(ui.Button(custom_id=cid, label=label, emoji=bot.texts.emoji(emoji), style=STYLE[style]))


def btn(bot, cid: str, label_key: str, emoji: str | None = None, style: str = "secondary", t=None) -> Route:
    """文字來自 texts 的 label_key，emoji 來自 [emoji].{emoji}。"""
    return btn_text(bot, cid, (t or bot.texts).t(label_key), emoji, style)


def link_btn(bot, url: str, label_key: str, emoji: str | None = None) -> ui.Button:
    return ui.Button(url=url, label=bot.texts.t(label_key), emoji=bot.texts.emoji(emoji))


def view(*items) -> ui.View:
    v = ui.View(timeout=None)
    for i in items:
        v.add_item(i)
    return v


class BaseModal(ui.Modal):
    def __init__(self, bot, *, title: str):
        super().__init__(title=title[:45], timeout=None)
        self.bot = bot

    async def on_error(self, interaction: discord.Interaction, error: Exception) -> None:
        log.error("modal 失敗", exc_info=error)
        try:
            await say(interaction, self.bot.texts.of(interaction).t("common.error"))
        except discord.HTTPException:
            pass


def label(text: str, component, description: str | None = None) -> ui.Label:
    return ui.Label(text=text[:45], component=component, description=description[:100] if description else None)


def text_field(text: str, *, custom_id: str, paragraph=False, required=True, min_len=None, max_len=100,
               default: str | None = None, description: str | None = None) -> tuple[ui.TextInput, ui.Label]:
    inp = ui.TextInput(custom_id=custom_id, style=discord.TextStyle.paragraph if paragraph else discord.TextStyle.short,
                       required=required, min_length=min_len, max_length=max_len, default=default or None)
    return inp, label(text, inp, description)


def agree_field(t, texts: list[str]) -> tuple[ui.CheckboxGroup, ui.Label]:
    """單一 checkbox 無法設為必填，改用 checkbox group 並要求全部勾選。"""
    opts = [discord.CheckboxGroupOption(label=s[:100], value=str(i)) for i, s in enumerate(texts)]
    group = ui.CheckboxGroup(custom_id="agree", options=opts, required=True, min_values=len(opts), max_values=len(opts))
    return group, label(t.t("common.agree_label"), group)


def upload_field(text: str, description: str, *, required: bool) -> tuple[ui.FileUpload, ui.Label]:
    up = ui.FileUpload(custom_id="evidence", required=required, min_values=1 if required else 0, max_values=10)
    return up, label(text, up, description)


def mentions(*, roles=(), users=()) -> discord.AllowedMentions:
    """只允許指定的提及。AllowedMentions 預設會允許 @everyone，必須明確關掉。"""
    return discord.AllowedMentions(everyone=False, replied_user=False,
                                   roles=[discord.Object(r) for r in roles], users=[discord.Object(u) for u in users])


def roles_of(user) -> list[int]:
    return [r.id for r in getattr(user, "roles", [])]