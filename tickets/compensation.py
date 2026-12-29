from __future__ import annotations

import discord

from core.store import Draft
from core.ui import BaseModal, RouteSelect, agree_field, route, say, text_field, upload_field, view

from . import forms

CURRENCIES = ["yuzu", "silly"]  # 對應 comp.types 的前兩項；其餘種類沒有批准按鈕


async def start(bot, it: discord.Interaction) -> None:
    t = bot.texts.of(it)
    options = [discord.SelectOption(label=s, value=str(i)) for i, s in enumerate(t.list("comp.types"))]
    select = RouteSelect(discord.ui.Select(custom_id="comp_type:s", placeholder=t.t("comp.select"), options=options))
    await it.response.send_message(t.t("comp.intro"), view=view(select), ephemeral=True)


class CompModal(BaseModal):
    def __init__(self, bot, d: Draft, t):
        super().__init__(bot, title=t.t("comp.modal_title"))
        self.draft_id = d.id
        self.target, lab = text_field(t.t("comp.target"), custom_id="target", max_len=100, default=d.inputs.get("target"))
        self.add_item(lab)
        self.period, lab = text_field(t.t("comp.period"), custom_id="period", required=False, max_len=100, default=d.inputs.get("period"))
        self.add_item(lab)
        currency = d.inputs.get("currency")  # 只有柚子幣／傻幣補償才必填金額
        self.amount, lab = text_field(t.t(f"comp.amount_{currency}" if currency else "comp.amount"), custom_id="amount",
                                      required=bool(currency), max_len=12, default=d.inputs.get("amount"))
        self.add_item(lab)
        self.evidence, lab = upload_field(t.t("comp.evidence"), t.t("comp.evidence_desc"), required=True)
        self.add_item(lab)
        self.agree, lab = agree_field(t, [t.t("comp.agree"), t.t("common.agree_tz")])
        self.add_item(lab)

    async def on_submit(self, it: discord.Interaction) -> None:
        bot, t = self.bot, self.bot.texts.of(it)
        await it.response.defer(ephemeral=True)
        d = bot.store.draft(self.draft_id, it.user.id)
        if d is None:
            return await it.edit_original_response(content=t.t("common.expired"))
        target, period, amount = (x.value.strip() for x in (self.target, self.period, self.amount))
        d.inputs.update(target=target, period=period, amount=amount)
        d.ready = False
        retry = f"comp_edit:{d.id}"
        if amount and not (amount.isascii() and amount.isdigit()):
            return await forms.show_retry(bot, it, t.t("common.bad_amount"), retry)
        currency = d.inputs.get("currency")
        if currency and (not amount or int(amount) == 0):
            return await forms.show_retry(bot, it, t.t("comp.amount_required"), retry)
        files = list(self.evidence.values)
        if not files or not all((f.content_type or "").startswith("image/") for f in files):
            return await forms.show_retry(bot, it, t.t("common.need_file"), retry)
        if not await forms.save_attachments(bot, d, files):
            return await forms.show_retry(bot, it, t.t("common.too_large"), retry)
        d.fields = [("field.comp_target", target), ("field.comp_type", {"item": ["comp.types", d.inputs["type_index"]]})]
        if period:
            d.fields.append(("field.period", period))
        if amount:
            d.fields.append((f"field.amount_{currency or 'yuzu'}", amount))
        d.fields.append(("field.agree", {"keys": ["comp.agree", "common.agree_tz"]}))
        d.ready = True
        await forms.show_confirm(bot, it, d, "comp.confirm", retry)


@route("comp_type")
async def type_selected(bot, it: discord.Interaction, _: str) -> None:
    """下拉選單選完直接開 modal (modal 最多 5 個欄位，種類只能放在這一步)。"""
    t = bot.texts.of(it)
    try:
        index = int(it.data["values"][0])
        if not 0 <= index < len(bot.texts.list("comp.types")):
            raise IndexError
    except (KeyError, IndexError, ValueError):
        return await say(it, t.t("common.expired"))
    d = bot.store.new_draft(it.user.id, "comp")
    d.inputs["type_index"] = index
    if index < len(CURRENCIES):
        d.inputs["currency"] = CURRENCIES[index]
    await it.response.send_modal(CompModal(bot, d, t))


@route("comp_edit")
async def edit(bot, it: discord.Interaction, draft_id: str) -> None:
    t = bot.texts.of(it)
    d = bot.store.draft(draft_id, it.user.id)
    if d is None:
        return await say(it, t.t("common.expired"))
    await it.response.send_modal(CompModal(bot, d, t))
