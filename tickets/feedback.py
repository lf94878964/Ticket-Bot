"""私訊評分與事後問卷。按鈕永久有效 (狀態存在紀錄檔)，各限一次。"""
from __future__ import annotations

import io

import discord

from core.ui import BaseModal, btn, btn_text, route, say, text_field, view
from core.util import truncate

from . import backend


async def send_dm(bot, t, transcript: bytes) -> None:
    user = bot.get_user(t.opener_id) or await bot.fetch_user(t.opener_id)
    texts = bot.texts
    unit = "" if texts.emoji("rate") else "星"  # 沒設定 emoji 時改用文字，按鈕才看得懂
    stars = [btn_text(bot, f"rate:{t.id}:{n}", f"{n}{unit}", "rate") for n in range(1, 6)]
    content = texts.f("feedback.dm", id=t.id, kind=t.label, reason=truncate(t.close_reason or "未填寫", 1000))
    await user.send(content, file=discord.File(io.BytesIO(transcript), filename=f"{t.id}.html"), view=view(*stars))


def _owned_closed(t, user: int) -> bool:
    return t.opener_id == user and t.status == "closed"


@route("rate")
async def rate(bot, it: discord.Interaction, tid: str, stars: str) -> None:
    if not stars.isdigit() or not 1 <= int(stars) <= 5:
        return
    n = int(stars)

    def apply(t):
        if not _owned_closed(t, it.user.id) or t.rating is not None:
            return False
        t.rating = n
        t.log_action(it.user.id, f"評價 {n} 星")
    if bot.store.update(tid, apply) is None:
        return await say(it, bot.texts.t("feedback.used"))
    await it.response.edit_message(content=bot.texts.f("feedback.rated", stars="⭐" * n),
                                   view=view(btn(bot, f"survey:{tid}", "feedback.btn_survey", "survey", "primary")))
    await backend.sync(bot, tid)


class SurveyModal(BaseModal):
    def __init__(self, bot, tid: str):
        super().__init__(bot, title=bot.texts.t("feedback.modal_title"))
        self.tid = tid
        self.text, lab = text_field(bot.texts.t("feedback.question"), custom_id="survey", paragraph=True, max_len=2000)
        self.add_item(lab)

    async def on_submit(self, it: discord.Interaction) -> None:
        bot, text = self.bot, self.text.value  # 保留原文 (不 trim)

        def apply(t):
            if not _owned_closed(t, it.user.id) or t.survey is not None:
                return False
            t.survey = text
            t.log_action(it.user.id, "填寫事後問卷")
        if bot.store.update(self.tid, apply) is None:
            return await say(it, bot.texts.t("feedback.used"))
        await it.response.edit_message(content=bot.texts.t("feedback.done"), view=None)  # 移除按鈕
        await backend.post_survey(bot, self.tid, text)
        await backend.sync(bot, self.tid)


@route("survey")
async def survey_modal(bot, it: discord.Interaction, tid: str) -> None:
    t = bot.store.get(tid)
    if not t or not _owned_closed(t, it.user.id) or t.survey is not None:
        return await say(it, bot.texts.t("feedback.used"))
    await it.response.send_modal(SurveyModal(bot, tid))
