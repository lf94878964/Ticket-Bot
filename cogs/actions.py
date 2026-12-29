"""slash 與前綴指令共用的動作。每個動作回傳 (給操作者的文字, 回覆後才執行的動作或 None)。"""
from __future__ import annotations

from dataclasses import dataclass

import discord

from core.perms import Level
from core.ui import mentions
from core.util import now, truncate
from tickets import backend, claim, closing, panel, stats

NOT_TICKET = "請在開啟中的客服單討論串內使用。"

# 動作名稱 → permissions.json 的 key
PERMISSION = {"claim": "claim", "info": "info", "send": "send", "add": "add", "remove": "remove", "transfer": "transfer",
              "close": "close", "history": "history", "suspend": "suspend", "unsuspend": "suspend", "panel": "panel",
              "reply": "send", "reply_list": "send", "reply_add": "reply_manage", "reply_remove": "reply_manage",
              "stats": "stats", "staff_add": "staff", "staff_remove": "staff", "staff_list": "staff", "reload": "reload"}


@dataclass
class Ctx:
    user: int
    roles: list
    channel: int


def _current(bot, ctx: Ctx):
    t = bot.store.by_thread(ctx.channel)
    return t if t and t.status == "open" else None


async def _changed(bot, tid: str, actor: int, action: str, fn=None) -> None:
    def apply(t):
        if fn:
            fn(t)
        t.log_action(actor, action)
    bot.store.update(tid, apply)
    try:
        await backend.sync(bot, tid)
    except Exception:
        pass


async def run(bot, ctx: Ctx, action: str, **a):
    if not bot.allowed(ctx.user, ctx.roles, PERMISSION[action]):
        return bot.texts.t("common.no_permission"), None
    me = ctx.user
    handler = globals()[f"_{action}"]
    return await handler(bot, ctx, me, **a)


async def _claim(bot, ctx, me):
    t = _current(bot, ctx)
    if not t:
        return NOT_TICKET, None
    return await claim.claim(bot, t.id, me), None


async def _info(bot, ctx, me):
    t = bot.store.by_thread(ctx.channel)
    if not t:
        return NOT_TICKET, None
    who = f"<@{t.assignee}>" if t.assignee else "無"
    return f"{t.id} {t.label}\n開單者：<@{t.opener_id}>\n負責客服：{who}\n開單時間：<t:{t.created_at}:f>", None


async def _post(bot, t, me, text: str, action: str) -> None:
    thread = await bot.channel_of(t.thread_id)
    title = bot.texts.of(t.lang).t("ticket.staff_reply")
    await thread.send(embed=discord.Embed(title=title, description=truncate(text, 4000), color=0x5865F2))

    def apply(x):
        x.first_response_at = x.first_response_at or now()
        x.log_action(me, action)
    bot.store.update(t.id, apply)


async def _send(bot, ctx, me, text: str):
    t = _current(bot, ctx)
    if not t:
        return NOT_TICKET, None
    if not text.strip():
        return "請輸入內容。", None
    await _post(bot, t, me, text, "以客服身分發送訊息")
    return "已發送。", None


def reply_titles(bot) -> dict[str, str]:
    """指令上顯示的名稱 → 範本代號。自訂範本的代號就是名稱。"""
    out = {v["title"]: key for key, v in bot.texts.table.get("replies", {}).items()}
    out.update({name: name for name in bot.store.replies})
    return out


async def _reply(bot, ctx, me, name: str):
    t = _current(bot, ctx)
    if not t:
        return NOT_TICKET, None
    key = reply_titles(bot).get(name, name)
    if key in bot.store.replies:
        text = bot.store.replies[key]
    elif key in bot.texts.table.get("replies", {}):
        entry = bot.texts.of(t.lang)._get(f"replies.{key}") or {}
        text = entry.get("text") or bot.texts.table["replies"][key]["text"]
    else:
        return "找不到這個範本。可用：" + "、".join(reply_titles(bot)), None
    await _post(bot, t, me, text, f"罐頭回覆: {name}")
    return "已發送。", None


async def _reply_list(bot, ctx, me):
    return "可用範本：" + ("、".join(reply_titles(bot)) or "無"), None


async def _reply_add(bot, ctx, me, name: str, text: str):
    name, text = name.strip(), text.strip()
    if not name or not text or len(name) > 50:
        return "名稱 (50 字內) 與內容都要填。", None
    if name not in bot.store.replies and name in reply_titles(bot):
        return "這個名稱已被內建範本使用。", None
    bot.store.save_reply(name, text)
    return f"已儲存範本「{name}」。", None


async def _reply_remove(bot, ctx, me, name: str):
    if name not in bot.store.replies:
        return "只能刪除自訂範本；內建範本請改 texts 資料夾的 [replies]。", None
    bot.store.save_reply(name, None)
    return f"已刪除範本「{name}」。", None


async def _stats(bot, ctx, me, days: int = 7):
    if not 1 <= days <= 3650:
        return "天數需介於 1 到 3650。", None
    return stats.report(bot, days), None


async def _add(bot, ctx, me, user: int):
    t = _current(bot, ctx)
    if not t:
        return NOT_TICKET, None
    await (await bot.channel_of(t.thread_id)).add_user(discord.Object(user))
    await _changed(bot, t.id, me, f"加入 {user}", lambda x: x.participants.append(user) if user not in x.participants else None)
    return f"已將 <@{user}> 加入。", None


async def _remove(bot, ctx, me, user: int):
    t = _current(bot, ctx)
    if not t:
        return NOT_TICKET, None
    if user == t.opener_id:
        return "不能移除開單者，請改用關單。", None
    await (await bot.channel_of(t.thread_id)).remove_user(discord.Object(user))
    await _changed(bot, t.id, me, f"移除 {user}", lambda x: setattr(x, "participants", [u for u in x.participants if u != user]))
    return f"已將 <@{user}> 移除。", None


async def _transfer(bot, ctx, me, user: int):
    t = _current(bot, ctx)
    if not t:
        return NOT_TICKET, None
    roles = await bot.roles_in_guild(t.guild_id, user)
    if roles is None or bot.level(user, roles) < Level.SUPPORT:
        return "交接對象必須是客服以上人員。", None
    thread = await bot.channel_of(t.thread_id)
    await thread.add_user(discord.Object(user))
    await _changed(bot, t.id, me, f"交接給 {user}", lambda x: setattr(x, "assignee", user))
    await thread.send(bot.texts.of(t.lang).f("ticket.transferred", user=user), allowed_mentions=mentions(users=[user]))
    return "已交接。", None


async def _close(bot, ctx, me, reason: str | None = None):
    t = _current(bot, ctx)
    if not t:
        return NOT_TICKET, None
    if reason:  # 實際關單在回覆之後執行，否則回覆會把封存的討論串重新打開
        async def after():
            await closing.close_ticket(bot, t.id, me, reason)
        return bot.texts.t("ticket.closing"), after
    # 不附原因時走按鈕的二次確認
    thread = await bot.channel_of(t.thread_id)
    from core.ui import btn, view
    await thread.send(bot.texts.t("ticket.confirm_close"),
                      view=view(btn(bot, f"close_yes:{t.id}", "ticket.btn_confirm", "confirm", "danger")))
    return "請按確認按鈕完成關單。", None


async def _history(bot, ctx, me, user: int):
    items = bot.store.find(lambda t: t.opener_id == user)
    if not items:
        return "沒有紀錄。", None
    lines = [f"{t.id} {t.label} {t.status} <#{t.thread_id}>" + (f" {t.rating}⭐" if t.rating else "") for t in reversed(items[-15:])]
    return f"<@{user}> 共 {len(items)} 張：\n" + "\n".join(lines), None


async def _suspend(bot, ctx, me, user: int, reason: str = ""):
    guild_roles = await bot.roles_in_guild(bot.guild_id, user) or []
    if bot.level(user, guild_roles) >= bot.level(me, ctx.roles):
        return "不能停權同級或更高級別的人員。", None
    reason = reason.strip() or "濫用客服單"
    bot.store.suspend(user, me, reason)
    return f"已停止 <@{user}> 使用客服單。原因：{reason}", None


async def _unsuspend(bot, ctx, me, user: int):
    bot.store.unsuspend(user)
    return f"已解除 <@{user}> 的客服停權。(伺服器封鎖需另外手動解除)", None


async def _panel(bot, ctx, me):
    await panel.publish(bot, force=True)
    return "面板已重新發送。", None


async def _staff_add(bot, ctx, me, user: int, level: Level):
    if level not in (Level.ADMIN, Level.SUPPORT):
        return "級別只能是 admin 或 support；總管理員請改 permissions.json。", None

    def apply(p):
        p["admins"] = [u for u in p["admins"] if u != user]
        p["supports"] = [u for u in p["supports"] if u != user]
        p["admins" if level == Level.ADMIN else "supports"].append(user)
    bot.perms.update(apply)
    return f"已將 <@{user}> 設為{level.label}。", None


async def _staff_remove(bot, ctx, me, user: int):
    def apply(p):
        p["admins"] = [u for u in p["admins"] if u != user]
        p["supports"] = [u for u in p["supports"] if u != user]
    bot.perms.update(apply)
    return f"已移除 <@{user}> 的個人權限。(身分組權限與總管理員不受影響)", None


async def _staff_list(bot, ctx, me):
    d = bot.perms.data

    def fmt(ids, prefix="@"):
        return " ".join(f"<{prefix}{i}>" for i in ids) or "無"
    return (f"總管理員：{fmt(d['super_admins'])}\n管理員：{fmt(d['admins'])}　身分組：{fmt(d['admin_roles'], '@&')}\n"
            f"客服：{fmt(d['supports'])}　身分組：{fmt(d['support_roles'], '@&')}"), None


async def _reload(bot, ctx, me):
    """文字、權限、起始編號各自重載；有錯的保留舊設定並回報。"""
    from core.config import Config
    lines = []
    for label, fn in (("文字與 emoji", bot.texts.reload), ("權限", bot.perms.reload)):
        try:
            fn()
            lines.append(f"✓ {label}")
        except Exception as e:
            lines.append(f"✗ {label}: {e}")
    try:
        cfg = Config.load(bot.cfg_path)
        lines.append(f"✓ 起始編號 (下一張：T{bot.store.raise_start(cfg.start_number):06d})")
    except (Exception, SystemExit) as e:
        lines.append(f"✗ config.toml: {e}")
    try:
        await panel.publish(bot, force=False)
    except Exception as e:
        lines.append(f"✗ 面板更新: {e}")
    lines.append("config.toml 的其他項目需重新啟動才生效。")
    return "\n".join(lines), None
