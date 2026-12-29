"""私訊評分與事後問卷。按鈕永久有效 (狀態存在紀錄檔)，各限一次。"""
from __future__ import annotations

import io

import discord

from core.ui import BaseModal, btn, btn_text, route, say, text_field, view
from core.util import truncate

from . import backend


async def send_dm(bot, t, transcript: bytes) -> None:
    user = bot.get_user(t.opener_id) or await bot.fetch_user(t.opener_id)
    texts = bot.texts.of(t.lang)
    unit = "" if texts.emoji("rate") else "星"  # 沒設定 emoji 時改用文字，按鈕才看得懂
    stars = [btn_text(bot, f"rate:{t.id}:{n}", f"{n}{unit}", "rate") for n in range(1, 6)]
    reason = texts.t(t.close_reason_key) if t.close_reason_key else (t.close_reason or texts.t("feedback.no_reason"))
    content = texts.f("feedback.dm", id=t.id, kind=texts.t(f"kind.{t.kind}"), reason=truncate(reason, 1000))
    await user.send(content, file=discord.File(io.BytesIO(transcript), filename=f"{t.id}.html"), view=view(*stars))


def _append(it: discord.Interaction, line: str) -> str:
    """保留私訊原本的內容 (單號、關單原因)，新訊息接在後面。"""
    original = it.message.content if it.message else ""
    return truncate(f"{original}\n\n{line}".strip(), 2000)


def _owned_closed(t, user: int) -> bool:
    return t.opener_id == user and t.status == "closed"


@route("rate")
async def rate(bot, it: discord.Interaction, tid: str, stars: str) -> None:
    if not stars.isdigit() or not 1 <= int(stars) <= 5:
        return
    n = int(stars)
    texts = bot.texts.of(it)

    def apply(t):
        if not _owned_closed(t, it.user.id) or t.rating is not None:
            return False
        t.rating = n
        t.log_action(it.user.id, f"評價 {n} 星")
    if bot.store.update(tid, apply) is None:
        return await say(it, texts.t("feedback.used"))
    await it.response.edit_message(content=_append(it, texts.f("feedback.rated", stars="⭐" * n)),
                                   view=view(btn(bot, f"survey:{tid}", "feedback.btn_survey", "survey", "primary", texts)))
    await backend.sync(bot, tid)


class SurveyModal(BaseModal):
    def __init__(self, bot, tid: str, t):
        super().__init__(bot, title=t.t("feedback.modal_title"))
        self.tid = tid
        self.text, lab = text_field(t.t("feedback.question"), custom_id="survey", paragraph=True, max_len=2000)
        self.add_item(lab)

    async def on_submit(self, it: discord.Interaction) -> None:
        bot, text = self.bot, self.text.value  # 保留原文 (不 trim)

        def apply(t):
            if not _owned_closed(t, it.user.id) or t.survey is not None:
                return False
            t.survey = text
            t.log_action(it.user.id, "填寫事後問卷")
        if bot.store.update(self.tid, apply) is None:
            return await say(it, bot.texts.of(it).t("feedback.used"))
        await it.response.edit_message(content=_append(it, bot.texts.of(it).t("feedback.done")), view=None)  # 移除按鈕
        await backend.post_survey(bot, self.tid, text)
        await backend.sync(bot, self.tid)


@route("survey")
async def survey_modal(bot, it: discord.Interaction, tid: str) -> None:
    t = bot.store.get(tid)
    if not t or not _owned_closed(t, it.user.id) or t.survey is not None:
        return await say(it, bot.texts.of(it).t("feedback.used"))
    await it.response.send_modal(SurveyModal(bot, tid, bot.texts.of(it)))
