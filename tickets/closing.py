"""關單：確認 → 移出開單者 → 匯出紀錄 → 後台 + 私訊 → 最後才鎖定並關閉討論串。"""
from __future__ import annotations

import asyncio
import logging

import discord

from core.ui import BaseModal, btn, roles_of, route, say, text_field, view
from core.util import now

from . import backend, feedback, transcript

log = logging.getLogger(__name__)


def _confirm(bot, yes_cid: str, text_key: str) -> dict:
    return dict(content=bot.texts.t(text_key), ephemeral=True, view=view(
        btn(bot, yes_cid, "ticket.btn_confirm", "confirm", "danger"),
        btn(bot, "dismiss:x", "common.btn_cancel", "cancel"),
    ))


@route("dismiss")
async def dismiss(bot, it, _):
    await it.response.edit_message(content=bot.texts.of(it).t("common.cancelled"), view=None)


class CloseReasonModal(BaseModal):
    def __init__(self, bot, tid: str):
        super().__init__(bot, title=bot.texts.t("ticket.close_modal_title"))
        self.tid = tid
        self.reason, lab = text_field(bot.texts.t("ticket.close_reason"), custom_id="reason", paragraph=True, max_len=1000)
        self.add_item(lab)

    async def on_submit(self, it: discord.Interaction) -> None:
        if not await _guard(self.bot, it, self.tid, "close"):
            return
        await say(it, self.bot.texts.t("ticket.closing"))
        await close_ticket(self.bot, self.tid, it.user.id, self.reason.value.strip())


async def _guard(bot, it: discord.Interaction, tid: str, perm: str):
    """權限與狀態檢查；通過回傳工單。"""
    if not bot.allowed_it(it, perm):
        await say(it, bot.texts.t("common.no_permission"))
        return None
    t = bot.store.get(tid)
    if t is None or t.status != "open":
        await say(it, bot.texts.t("ticket.already_closed"))
        return None
    return t


@route("close")
async def close_btn(bot, it, tid):
    if await _guard(bot, it, tid, "close"):
        await it.response.send_message(**_confirm(bot, f"close_yes:{tid}", "ticket.confirm_close"))


@route("lclose")
async def lclose_btn(bot, it, tid):
    if await _guard(bot, it, tid, "close"):
        await it.response.send_message(**_confirm(bot, f"lclose_yes:{tid}", "ticket.confirm_close"))


@route("lban")
async def lban_btn(bot, it, tid):
    if await _guard(bot, it, tid, "left_suspend"):
        await it.response.send_message(**_confirm(bot, f"lban_yes:{tid}", "ticket.confirm_ban"))


@route("close_r")
async def close_reason_btn(bot, it, tid):
    if await _guard(bot, it, tid, "close"):
        await it.response.send_modal(CloseReasonModal(bot, tid))


async def _do(bot, it, tid: str, perm: str, reason_key: str | None, suspend: bool = False) -> None:
    ticket = await _guard(bot, it, tid, perm)
    if not ticket:
        return
    await it.response.edit_message(content=bot.texts.t("ticket.closing"), view=None)
    if suspend:
        await _suspend_opener(bot, ticket, it.user.id)
    reason = bot.texts.t(reason_key) if reason_key else None
    await close_ticket(bot, tid, it.user.id, reason, reason_key)


@route("close_yes")
async def close_yes(bot, it, tid):
    await _do(bot, it, tid, "close", None)


@route("lclose_yes")
async def lclose_yes(bot, it, tid):
    await _do(bot, it, tid, "close", "ticket.left_reason")


@route("lban_yes")
async def lban_yes(bot, it, tid):
    await _do(bot, it, tid, "left_suspend", "ticket.left_ban_reason", suspend=True)


async def _suspend_opener(bot, t, by: int) -> None:
    reason = bot.texts.t("ticket.left_ban_reason")
    mode = bot.cfg.suspend_action
    if mode != "guild":
        bot.store.suspend(t.opener_id, by, reason)
    if mode != "ticket":
        await bot.get_guild(t.guild_id).ban(discord.Object(t.opener_id), reason=reason)
    bot.store.update(t.id, lambda x: x.log_action(by, f"停權開單者: {reason}"))


async def close_ticket(bot, tid: str, by: int, reason: str | None, reason_key: str | None = None) -> bool:
    """回傳 False 代表該單不是開啟中 (避免重複關單)。"""
    def claim(t):
        if t.status != "open":
            return False
        t.status = "closing"
    if bot.store.update(tid, claim) is None:
        return False
    try:
        await _finish(bot, bot.store.get(tid), by, reason, reason_key)
        return True
    except Exception:
        bot.store.update(tid, lambda t: setattr(t, "status", "open") if t.status == "closing" else False)  # 讓客服可以再按一次
        raise


async def _finish(bot, ticket, by: int, reason: str | None, reason_key: str | None) -> None:
    thread = await bot.channel_of(ticket.thread_id)
    try:  # 開單者已退群時移除會失敗，屬正常
        await thread.remove_user(discord.Object(ticket.opener_id))
    except discord.HTTPException as e:
        log.warning("移出開單者失敗: %s", e)
    data = await transcript.export(bot, ticket)

    def done(t):
        t.status, t.closed_at, t.closed_by, t.close_reason = "closed", now(), by, reason
        t.close_reason_key = reason_key
        t.log_action(by, "關單")
    closed = bot.store.update(ticket.id, done)

    # 以下任一步失敗都不回滾：紀錄檔已存在 data/，單子已結案
    try:
        await backend.sync(bot, closed.id)
        await backend.post_transcript(bot, bot.store.get(closed.id), data)
    except Exception:
        log.exception("後台紀錄失敗")
    try:
        await feedback.send_dm(bot, closed, data)
    except Exception as e:
        log.warning("私訊開單者失敗: %s", e)
        bot.store.update(closed.id, lambda t: setattr(t, "dm_failed", True))
        try:
            await backend.sync(bot, closed.id)
        except Exception:
            pass
    # 必須是最後一步：之後任何發到討論串的訊息都會讓它重新開啟
    await _lock_and_archive(bot, thread, closed)


async def _lock_and_archive(bot, thread, t) -> None:
    last = None
    for attempt in range(3):
        try:
            await thread.edit(locked=True, archived=True)
            return
        except discord.HTTPException as e:
            last = e
            await asyncio.sleep(attempt + 1)
    log.error("鎖定/封存討論串失敗: %s", last)
    try:
        channel = await bot.channel_of(bot.cfg.backend)
        await channel.send(f"{t.id} 無法鎖定並關閉討論串 <#{t.thread_id}>，請確認機器人有「管理討論串」權限。")
    except discord.HTTPException:
        pass
