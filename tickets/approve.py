"""批准補償 → 發送固定格式訊息給主機器人 → 接收入帳結果。"""
from __future__ import annotations

import re

import discord

from core.ui import BaseModal, mentions, route, say, text_field
from core.util import now

from . import backend, followup

RESEND_AFTER = 600  # 超過這麼久沒回覆，允許管理員確認後重送


def request_message(user: int, currency: str, amount: int) -> str:
    """與主機器人約定的格式，請勿任意更改。"""
    return f"### 管理員已批准補償申請\n- 申請：`{user}`\n- 種類：`{currency}`\n- 金額：`{amount}`"


def result_code(content: str) -> int | None:
    """回覆訊息的狀態碼；200 必須同時帶有成功標題。"""
    m = re.search(r"狀態碼[ 　]*[：:][ 　*`]*(\d+)", content)
    if not m:
        return None
    code = int(m.group(1))
    return code if code != 200 or "已執行補償" in content else None


def blocker(t) -> str | None:
    c = t.compensation
    if c and c["status"] == "done":
        return "approve.done"
    if c and c["status"] == "pending" and now() - c["sent_at"] < RESEND_AFTER:
        return "approve.pending"
    return None


def _check(bot, it: discord.Interaction, tid: str):
    """回傳 (工單, None) 或 (None, 錯誤訊息)。"""
    t = bot.texts
    if not bot.allowed_it(it, "approve_comp"):
        return None, t.t("common.no_permission")
    if not bot.cfg.main_bot_id:
        return None, t.t("approve.not_configured")
    ticket = bot.store.get(tid)
    if not ticket or ticket.status != "open" or not ticket.currency:
        return None, t.t("ticket.already_closed")
    key = blocker(ticket)
    return (None, t.t(key)) if key else (ticket, None)


class ApproveModal(BaseModal):
    def __init__(self, bot, ticket):
        t = bot.texts
        super().__init__(bot, title=t.t("approve.modal_title"))
        self.tid = ticket.id
        if ticket.compensation and ticket.compensation["status"] == "pending":
            self.add_item(discord.ui.TextDisplay(t.t("approve.retry_warning")))
        amount = (ticket.compensation or {}).get("amount") or ticket.requested_amount
        self.amount, lab = text_field(f"{t.t('approve.amount')}（{ticket.currency}）", custom_id="amount", max_len=12,
                                      default=str(amount) if amount else None)
        self.add_item(lab)

    async def on_submit(self, it: discord.Interaction) -> None:
        bot, t = self.bot, self.bot.texts
        await it.response.defer(ephemeral=True)
        ticket, err = _check(bot, it, self.tid)
        if err:
            return await it.edit_original_response(content=err)
        text = self.amount.value.strip()
        if not (text.isascii() and text.isdigit() and 0 < int(text)):
            return await it.edit_original_response(content=t.t("approve.bad_amount"))
        amount = int(text)
        previous = ticket.compensation

        def claim(x):  # 在同一個原子操作內再檢查一次，避免兩位管理員同時批准造成重複發放
            if x.status != "open" or blocker(x):
                return False
            x.compensation = {"status": "pending", "amount": amount, "approved_by": it.user.id, "sent_at": now(), "code": None}
            x.log_action(it.user.id, f"批准補償 {amount}")
        claimed = bot.store.update(self.tid, claim)
        if claimed is None:
            return await it.edit_original_response(content=t.t("approve.pending"))
        try:
            thread = await bot.channel_of(claimed.thread_id)
            await thread.add_user(discord.Object(bot.cfg.main_bot_id))  # 主機器人要在私密討論串裡才收得到訊息
            await thread.send(request_message(claimed.opener_id, claimed.currency, amount))
        except Exception:
            bot.store.update(self.tid, lambda x: setattr(x, "compensation", previous))
            raise
        try:
            await backend.sync(bot, self.tid)
        except Exception:
            pass
        await it.edit_original_response(content=t.t("approve.sent"))


@route("capprove")
async def clicked(bot, it: discord.Interaction, tid: str) -> None:
    ticket, err = _check(bot, it, tid)
    if err:
        return await say(it, err)
    await it.response.send_modal(ApproveModal(bot, ticket))


async def main_bot_message(bot, message: discord.Message) -> None:
    """只接受設定的主機器人，其他人貼同樣文字無效。"""
    main = bot.cfg.main_bot_id
    if not main or message.author.id != main:
        return
    code = result_code(message.content)
    ticket = bot.store.by_thread(message.channel.id)
    if code is None or ticket is None:
        return

    def apply(t):
        c = t.compensation
        if t.status != "open" or not c or c["status"] != "pending":
            return False
        c["status"] = "done" if code == 200 else "failed"
        c["code"] = code
        t.log_action(main, f"入帳結果 {code}")
    updated = bot.store.update(ticket.id, apply)
    if updated is None:
        return
    try:
        await backend.sync(bot, updated.id)
    except Exception:
        pass
    if code == 200:
        await followup.ask(bot, updated)
    else:
        role = bot.cfg.support_role
        await message.channel.send(bot.texts.f("approve.failed", role=role, code=code),
                                   allowed_mentions=mentions(roles=[role]))
