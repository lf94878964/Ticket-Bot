from __future__ import annotations

import logging

import discord

from core.store import Draft
from core.ui import BaseModal, agree_field, btn, route, say, text_field, upload_field, view
from core.util import truncate

from . import banlist, forms

log = logging.getLogger(__name__)


async def start(bot, it: discord.Interaction) -> None:
    await it.response.defer(ephemeral=True, thinking=True)  # 按鈕互動必須 thinking=True，否則會改到公開面板
    try:
        status, ban, deadline = await banlist.check(bot, it.user.id)
    except Exception as e:
        log.warning("停權清單查詢失敗: %s", e)
        return await it.edit_original_response(content=bot.texts.of(it).t("appeal.fetch_failed"))
    key = {"eligible": "appeal.eligible", "blocked": "appeal.blocked", "expired": "appeal.expired_window", "none": "appeal.no_record"}[status]
    await _show_entry(bot, it, ban, deadline, key, special=status != "eligible")


async def _show_entry(bot, it, ban, deadline, status_key: str, special: bool) -> None:
    t = bot.texts.of(it)
    d = bot.store.new_draft(it.user.id, "special" if special else "appeal")
    lines = [t.t(status_key)]
    if ban:
        reason = truncate(ban.reason, 800)
        lines.insert(0, t.f("appeal.info", reason=reason, at=ban.punished_at, deadline=deadline - 1))
        d.inputs["ban_reason"], d.inputs["ban_at"] = reason, str(ban.punished_at)
        if not special:
            d.deadline = deadline
    lines.append(t.f("appeal.process", days=bot.cfg.window_days))
    if special:
        lines.append(f"**{t.t('appeal.special_warning')}**")
        button = btn(bot, f"ap_form:{d.id}", "appeal.btn_special", "appeal_special", "danger", t)
    else:
        button = btn(bot, f"ap_form:{d.id}", "appeal.btn_fill", "appeal_fill", "primary", t)
    await it.edit_original_response(content=truncate("\n\n".join(lines), 2000), view=view(button))


class AppealModal(BaseModal):
    def __init__(self, bot, d: Draft, t):
        self.special = d.kind == "special"
        super().__init__(bot, title=t.t("appeal.modal_special_title" if self.special else "appeal.modal_title"))
        self.draft_id = d.id
        if self.special:
            self.add_item(discord.ui.TextDisplay(t.t("appeal.special_warning")))
            self.reason, lab = text_field(t.t("appeal.special_reason"), custom_id="reason", paragraph=True, min_len=50,
                                          max_len=300, default=d.inputs.get("reason"), description=t.t("appeal.special_reason_desc"))
        else:
            self.reason, lab = text_field(t.t("appeal.reason"), custom_id="reason", paragraph=True, min_len=30,
                                          max_len=1000, default=d.inputs.get("reason"))
        self.add_item(lab)
        self.evidence, lab = upload_field(t.t("appeal.evidence"), t.t("appeal.evidence_desc"), required=False)
        self.add_item(lab)
        if not self.special:
            self.note, lab = text_field(t.t("appeal.note"), custom_id="note", paragraph=True, required=False,
                                        max_len=300, default=d.inputs.get("note"))
            self.add_item(lab)
        self.agree, lab = agree_field(t, [t.t("appeal.agree"), t.t("common.agree_tz")])
        self.add_item(lab)

    async def on_submit(self, it: discord.Interaction) -> None:
        bot, t = self.bot, self.bot.texts.of(it)
        await it.response.defer(ephemeral=True)
        d = bot.store.draft(self.draft_id, it.user.id)
        if d is None:
            return await it.edit_original_response(content=t.t("common.expired"))
        reason = self.reason.value.strip()
        note = "" if self.special else self.note.value.strip()
        d.inputs.update(reason=reason, note=note)
        d.ready = False
        retry = f"ap_form:{d.id}"
        lo, hi = (50, 300) if self.special else (30, 1000)
        if not lo <= len(reason) <= hi:
            name = t.t("appeal.special_reason" if self.special else "appeal.reason")
            return await forms.show_retry(bot, it, t.f("common.too_short", field=name, min=lo, max=hi, len=len(reason)), retry)
        if not await forms.save_attachments(bot, d, list(self.evidence.values)):
            return await forms.show_retry(bot, it, t.t("common.too_large"), retry)
        if d.inputs.get("ban_reason"):
            d.fields = [("field.ban_reason", d.inputs["ban_reason"]), ("field.ban_at", f"<t:{d.inputs['ban_at']}:F>")]
        else:
            d.fields = [("field.ban_record", {"keys": ["field.no_record"]})]
        d.fields.append(("appeal.special_reason" if self.special else "appeal.reason", reason))
        if note:
            d.fields.append(("field.note", note))
        d.fields.append(("field.agree", {"keys": ["appeal.agree", "common.agree_tz"]}))
        d.ready = True
        process = truncate(t.f("appeal.process", days=bot.cfg.window_days), 1500)
        await forms.show_confirm(bot, it, d, "appeal.confirm", retry, process)


@route("ap_form")
async def open_modal(bot, it: discord.Interaction, draft_id: str) -> None:
    d = bot.store.draft(draft_id, it.user.id)
    if d is None:
        return await say(it, bot.texts.of(it).t("common.expired"))
    await it.response.send_modal(AppealModal(bot, d, bot.texts.of(it)))
