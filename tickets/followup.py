"""入帳後詢問「還有其他問題嗎」，逾時自動關單。"""
from __future__ import annotations

import asyncio
import logging

import discord

from core.ui import btn, mentions, route, say, view
from core.util import now

from . import closing

log = logging.getLogger(__name__)
_tasks: set = set()


async def ask(bot, t) -> None:
    seconds = bot.cfg.auto_close_seconds
    thread = await bot.channel_of(t.thread_id)
    await thread.send(
        bot.texts.of(t.lang).f("followup.ask", user=t.opener_id, seconds=seconds),
        allowed_mentions=mentions(users=[t.opener_id]),
        view=view(btn(bot, f"fu_done:{t.id}", "followup.btn_done", "followup_done", "success", bot.texts.of(t.lang)),
                  btn(bot, f"fu_more:{t.id}", "followup.btn_more", "followup_more", t=bot.texts.of(t.lang))),
    )
    deadline = now() + seconds  # 訊息送出後才開始計時
    bot.store.update(t.id, lambda x: setattr(x, "followup_deadline", deadline))
    _start_timer(bot, t.id, deadline, seconds)


def _start_timer(bot, tid: str, deadline: int, wait: float) -> None:
    async def run():
        await asyncio.sleep(wait)
        try:
            bot_id = bot.user.id
            if _claim(bot, tid, deadline, bot_id, "逾時未回應"):
                await closing.close_ticket(bot, tid, bot_id, bot.texts.t("followup.reason_timeout"), "followup.reason_timeout")
        except Exception:
            log.exception("%s 自動關單失敗", tid)
    task = asyncio.create_task(run())
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


def _claim(bot, tid: str, expected: int | None, actor: int, note: str):
    """取走期限；只有一方 (按鈕、留言、逾時) 會成功。"""
    def apply(t):
        if t.status != "open" or t.followup_deadline is None or (expected is not None and t.followup_deadline != expected):
            return False
        t.followup_deadline = None
        t.log_action(actor, note)
    return bot.store.update(tid, apply)


def resume(bot) -> None:
    """重啟後給開單者一段完整的回應時間。"""
    for t in bot.store.find(lambda t: t.status == "open" and t.followup_deadline is not None):
        _start_timer(bot, t.id, t.followup_deadline, bot.cfg.auto_close_seconds)


async def _is_opener(bot, it, tid: str) -> bool:
    t = bot.store.get(tid)
    if t and t.opener_id == it.user.id:
        return True
    await say(it, bot.texts.of(it).t("followup.only_opener"))
    return False


@route("fu_done")
async def done(bot, it: discord.Interaction, tid: str) -> None:
    if not await _is_opener(bot, it, tid):
        return
    if not _claim(bot, tid, None, it.user.id, "確認沒有其他問題"):
        return await say(it, bot.texts.of(it).t("followup.expired"))
    await say(it, bot.texts.of(it).t("ticket.closing"))
    await closing.close_ticket(bot, tid, it.user.id, bot.texts.t("followup.reason_done"), "followup.reason_done")


async def notify_support(bot, thread_id: int) -> None:
    role = bot.cfg.support_role
    thread = await bot.channel_of(thread_id)
    await thread.send(bot.texts.f("followup.more", role=role),
                      allowed_mentions=mentions(roles=[role]))


@route("fu_more")
async def more(bot, it: discord.Interaction, tid: str) -> None:
    if not await _is_opener(bot, it, tid):
        return
    if not _claim(bot, tid, None, it.user.id, "還有其他問題"):
        return await say(it, bot.texts.of(it).t("followup.expired"))
    await it.response.edit_message(view=None)  # 移除按鈕後通知客服
    await notify_support(bot, it.channel_id)


async def opener_message(bot, message: discord.Message) -> None:
    """開單者直接打字也算回應，不可把正在描述問題的人關掉。"""
    t = bot.store.by_thread(message.channel.id)
    if t and t.opener_id == message.author.id and _claim(bot, t.id, None, message.author.id, "留言回應"):
        await notify_support(bot, message.channel.id)
