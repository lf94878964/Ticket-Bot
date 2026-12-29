"""草稿確認 → 開私密討論串。"""
from __future__ import annotations

import logging
import shutil

import discord

from core.store import Draft, Ticket, kind_group
from core.ui import btn, mentions, route, view
from core.util import now, truncate

from . import backend, forms, panel

log = logging.getLogger(__name__)


@route("discard")
async def discarded(bot, it: discord.Interaction, did: str) -> None:
    if bot.store.take_draft(did, it.user.id):
        bot.store.drop_draft_files(did)
    await it.response.edit_message(content=bot.texts.of(it).t("common.cancelled"), embeds=[], view=None)


@route("confirm")
async def confirmed(bot, it: discord.Interaction, did: str) -> None:
    await it.response.defer()  # 之後可編輯同一則私密訊息
    t = bot.texts.of(it)
    d = bot.store.take_draft(did, it.user.id)
    if d is None:
        return await it.edit_original_response(content=t.t("common.expired"), embeds=[], view=None)
    # 送出當下再檢查一次：期限、停權、數量都可能已改變
    if not d.ready:
        problem = t.t("common.expired")
    elif d.deadline and now() >= d.deadline:
        problem = t.t("appeal.expired_window")
    else:
        problem = panel.blocked_reason(bot, it.user.id, d.kind, t)
    if problem:
        bot.store.put_draft(d)
        return await it.edit_original_response(content=problem, embeds=[], view=None)
    # 檢查到佔位之間沒有 await，同一人的第二份草稿一定看得到這個佔位
    key = (it.user.id, kind_group(d.kind))
    bot.store.creating[key] = bot.store.creating.get(key, 0) + 1
    try:
        thread_id = await create(bot, it, d)
    except Exception:
        bot.store.put_draft(d)
        raise
    finally:
        bot.store.creating[key] -= 1
        if not bot.store.creating[key]:
            del bot.store.creating[key]
    bot.store.drop_draft_files(did)
    await it.edit_original_response(content=t.f("common.opened", thread=thread_id), embeds=[], view=None)


async def create(bot, it: discord.Interaction, d: Draft) -> int:
    tid = bot.store.reserve_id()
    name = truncate(f"{tid}-{forms.d_label(d)}-{it.user.name}", 100)
    channel = await bot.channel_of(bot.cfg.panel)
    thread = await channel.create_thread(name=name, type=discord.ChannelType.private_thread,
                                         invitable=False, auto_archive_duration=10080)
    try:
        await _fill(bot, it, d, tid, thread)
    except Exception:
        await thread.delete()  # 不留下半套的討論串
        raise
    return thread.id


async def _fill(bot, it: discord.Interaction, d: Draft, tid: str, thread: discord.Thread) -> None:
    t = bot.texts
    lang = bot.texts.of(it).lang
    await thread.add_user(it.user)
    role = bot.cfg.support_role
    await thread.send(
        f"<@&{role}> <@{it.user.id}>\n{bot.texts.of(it).t('ticket.welcome')}",
        allowed_mentions=mentions(roles=[role], users=[it.user.id]),
    )
    folder = bot.store.draft_dir(d.id) / "attachments"
    files = [discord.File(folder / a["filename"], filename=a["filename"]) for a in d.attachments]
    fields = t.fields(d.fields)  # 討論串內的表單給客服看，固定繁中
    embeds = forms.fields_embeds(f"{forms.d_label(d)} {tid}", fields, copyable=True)
    for i, embed in enumerate(embeds):
        last = i == len(embeds) - 1
        kw = {}
        if last:  # 每則只放一個 embed，避免超過單則訊息 6000 字限制
            items = [btn(bot, f"claim:{tid}", "ticket.btn_claim", "claim", "primary"),
                     btn(bot, f"close:{tid}", "ticket.btn_close", "close", "danger"),
                     btn(bot, f"close_r:{tid}", "ticket.btn_close_reason", "close_reason")]
            if d.inputs.get("currency"):
                items.append(btn(bot, f"capprove:{tid}", "approve.btn", "comp_approve", "success"))
            kw = {"view": view(*items), "files": files}
        await thread.send(embed=embed, **kw)

    dest = bot.store.ticket_dir(tid) / "attachments"
    dest.mkdir(parents=True, exist_ok=True)
    for a in d.attachments:
        shutil.copy(folder / a["filename"], dest / a["filename"])

    amount = d.inputs.get("amount", "")
    ticket = Ticket(
        id=tid, kind=d.kind, status="open", guild_id=it.guild_id or 0, opener_id=it.user.id,
        opener_name=it.user.name, thread_id=thread.id, created_at=now(), fields=[list(f) for f in fields], lang=lang,
        attachments=list(d.attachments), currency=d.inputs.get("currency"),
        requested_amount=int(amount) if amount.isdigit() else None,
    )
    ticket.log_action(it.user.id, "開單")
    if d.kind == "special":
        ticket.log_action(it.user.id, "特殊事由申訴")
    bot.store.insert(ticket)
    try:  # 後台紀錄失敗不影響開單
        await backend.sync(bot, tid)
    except Exception:
        log.exception("後台紀錄失敗")
