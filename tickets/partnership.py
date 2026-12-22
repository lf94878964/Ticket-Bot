from __future__ import annotations

import re

import discord

from core.store import Draft
from core.ui import BaseModal, agree_field, btn, route, say, text_field, view

from . import forms

_PREFIXES = ("discord.gg/", "discord.com/invite/", "discordapp.com/invite/")


def invite_code(link: str) -> str | None:
    """只接受 Discord 官方邀請網域，回傳邀請碼。"""
    s = link.strip()
    s = s.removeprefix("https://").removeprefix("www.")
    for p in _PREFIXES:
        if s.startswith(p):
            code = s[len(p):].removesuffix("/")
            return code if re.fullmatch(r"[A-Za-z0-9\-]+", code) else None
    return None


async def start(bot, it: discord.Interaction) -> None:
    d = bot.store.new_draft(it.user.id, "partner")
    await it.response.send_message(bot.texts.t("partner.intro"), ephemeral=True,
                                   view=view(btn(bot, f"pt_form:{d.id}", "partner.btn_fill", "partner_fill", "primary")))


class PartnerModal(BaseModal):
    def __init__(self, bot, d: Draft):
        t = bot.texts
        super().__init__(bot, title=t.t("partner.modal_title"))
        self.draft_id = d.id
        self.invite, lab = text_field(t.t("partner.invite"), custom_id="invite", max_len=50, default=d.inputs.get("invite"))
        self.add_item(lab)
        self.promo, lab = text_field(t.t("partner.promo"), custom_id="promo", paragraph=True, max_len=1500, default=d.inputs.get("promo"))
        self.add_item(lab)
        self.agree, lab = agree_field(bot, [t.t("partner.agree_rules"), t.t("partner.agree_rep"), t.t("common.agree_tz")])
        self.add_item(lab)

    async def on_submit(self, it: discord.Interaction) -> None:
        bot, t = self.bot, self.bot.texts
        await it.response.defer(ephemeral=True)
        d = bot.store.draft(self.draft_id, it.user.id)
        if d is None:
            return await it.edit_original_response(content=t.t("common.expired"))
        link, promo = self.invite.value.strip(), self.promo.value.strip()
        d.inputs.update(invite=link, promo=promo)
        d.ready = False
        retry = f"pt_form:{d.id}"
        code = invite_code(link)
        if code is None:
            return await forms.show_retry(bot, it, t.t("partner.bad_link"), retry)
        try:
            invite = await bot.fetch_invite(code, with_counts=True, with_expiration=True)
        except discord.NotFound:
            return await forms.show_retry(bot, it, t.t("partner.invalid_invite"), retry)
        if invite.guild is None:
            return await forms.show_retry(bot, it, t.t("partner.invalid_invite"), retry)
        if invite.expires_at is not None:
            return await forms.show_retry(bot, it, t.f("partner.not_permanent", expires=invite.expires_at.isoformat()), retry)
        n = invite.approximate_member_count
        d.fields = [
            ("伺服器名稱", invite.guild.name), ("伺服器 ID", str(invite.guild.id)),
            ("伺服器人數", f"約 {n} 人" if n is not None else "未知"), ("邀請期限", "永久"),
            ("邀請連結", f"https://discord.gg/{code}"), ("合作宣傳文", promo),
            ("同意事項", f"{t.t('partner.agree_rules')}\n{t.t('partner.agree_rep')}\n{t.t('common.agree_tz')}"),
        ]
        d.ready = True
        await forms.show_confirm(bot, it, d, "partner.confirm", retry)


@route("pt_form")
async def open_modal(bot, it: discord.Interaction, draft_id: str) -> None:
    d = bot.store.draft(draft_id, it.user.id)
    if d is None:
        return await say(it, bot.texts.t("common.expired"))
    await it.response.send_modal(PartnerModal(bot, d))
