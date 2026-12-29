from __future__ import annotations

import discord

from core.store import Draft
from core.ui import BaseModal, agree_field, btn, route, say, text_field, upload_field, view

from . import forms


async def start(bot, it: discord.Interaction) -> None:
    d = bot.store.new_draft(it.user.id, "other")
    t = bot.texts.of(it)
    await it.response.send_message(t.t("other.intro"), ephemeral=True,
                                   view=view(btn(bot, f"ot_form:{d.id}", "other.btn_fill", "other_fill", "primary", t)))


class OtherModal(BaseModal):
    def __init__(self, bot, d: Draft, t):
        super().__init__(bot, title=t.t("other.modal_title"))
        self.draft_id = d.id
        self.subject, lab = text_field(t.t("other.subject"), custom_id="subject", max_len=100, default=d.inputs.get("subject"))
        self.add_item(lab)
        self.detail, lab = text_field(t.t("other.detail"), custom_id="detail", paragraph=True, max_len=1500, default=d.inputs.get("detail"))
        self.add_item(lab)
        self.evidence, lab = upload_field(t.t("other.evidence"), t.t("other.evidence_desc"), required=False)
        self.add_item(lab)
        self.agree, lab = agree_field(t, [t.t("common.agree_tz")])
        self.add_item(lab)

    async def on_submit(self, it: discord.Interaction) -> None:
        bot, t = self.bot, self.bot.texts.of(it)
        await it.response.defer(ephemeral=True)
        d = bot.store.draft(self.draft_id, it.user.id)
        if d is None:
            return await it.edit_original_response(content=t.t("common.expired"))
        subject, detail = self.subject.value.strip(), self.detail.value.strip()
        d.inputs.update(subject=subject, detail=detail)
        d.ready = False
        retry = f"ot_form:{d.id}"
        if not await forms.save_attachments(bot, d, list(self.evidence.values)):
            return await forms.show_retry(bot, it, t.t("common.too_large"), retry)
        d.fields = [("field.subject", subject), ("field.detail", detail), ("field.agree", {"keys": ["common.agree_tz"]})]
        d.ready = True
        await forms.show_confirm(bot, it, d, "other.confirm", retry)


@route("ot_form")
async def open_modal(bot, it: discord.Interaction, draft_id: str) -> None:
    d = bot.store.draft(draft_id, it.user.id)
    if d is None:
        return await say(it, bot.texts.of(it).t("common.expired"))
    await it.response.send_modal(OtherModal(bot, d, bot.texts.of(it)))
