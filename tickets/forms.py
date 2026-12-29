"""各申請表共用：附件下載、確認畫面、重新填寫。"""
from __future__ import annotations

import re
from datetime import datetime

import discord

from core.store import KIND_LABEL, Draft
from core.ui import btn, view
from core.util import TZ, safe_filename, truncate

MAX_TOTAL_BYTES = 8 * 1024 * 1024


def code_block(value: str) -> str:
    """包成程式碼區塊方便複製。內容裡的 ``` 插入零寬空格，避免區塊提早結束。"""
    while "```" in value:
        value = value.replace("```", "`\u200b``")
    # 程式碼區塊不會轉換 Discord 時間標記，先換成看得懂的 UTC+8 時間
    if m := re.fullmatch(r"<t:(\d+):F>", value):
        value = datetime.fromtimestamp(int(m[1]), TZ).strftime("%Y-%m-%d %H:%M (UTC+8)")
    return f"```\n{value or '無'}\n```"


def fields_embeds(title: str, fields: list, *, copyable: bool = False) -> list[discord.Embed]:
    """長文字拆成多個 embed 的 description (單一 embed 欄位上限 1024)。"""
    embeds, body = [], f"**{title}**\n"
    for name, value in fields:
        block = f"\n**{name}**\n{code_block(value) if copyable else value}\n"
        if len(body) + len(block) > 4000:
            embeds.append(discord.Embed(description=body, color=0x5865F2))
            body = ""
        body += block
    embeds.append(discord.Embed(description=truncate(body, 4096), color=0x5865F2))
    return embeds


async def save_attachments(bot, draft: Draft, files: list[discord.Attachment]) -> bool:
    """下載 modal 上傳的附件到草稿資料夾 (網址會過期，必須立刻存下來)。總量超過上限回傳 False。"""
    if len(files) > 10 or sum(f.size for f in files) > MAX_TOTAL_BYTES:
        return False
    folder = bot.store.draft_dir(draft.id) / "attachments"
    bot.store.drop_draft_files(draft.id)
    folder.mkdir(parents=True, exist_ok=True)
    draft.attachments = []
    for i, f in enumerate(files):
        name = f"{i}_{safe_filename(f.filename)}"
        data = await f.read()
        (folder / name).write_bytes(data)
        draft.attachments.append({"filename": name, "size": len(data)})
    return True


async def show_confirm(bot, it: discord.Interaction, d: Draft, confirm_key: str, edit_cid: str, extra: str = "") -> None:
    """顯示草稿內容與「確認開單」按鈕 (需先 defer)。"""
    t = bot.texts.of(it)
    fields = t.fields(d.fields)
    if d.attachments:
        fields.append((t.t("field.attachments"), "\n".join(a["filename"] for a in d.attachments)))
    await it.edit_original_response(
        content=f"{t.t('common.confirm_hint')}\n{extra}".strip(),
        embeds=fields_embeds(t.t(f"kind.{d.kind}"), fields),
        view=view(
            btn(bot, f"confirm:{d.id}", confirm_key, "confirm_open", "success", t),
            btn(bot, edit_cid, "common.btn_edit", "edit", t=t),
            btn(bot, f"discard:{d.id}", "common.btn_cancel", "cancel", t=t),
        ),
    )


async def show_retry(bot, it: discord.Interaction, message: str, edit_cid: str) -> None:
    """填寫內容有誤：保留已輸入的文字，給重新填寫按鈕 (需先 defer)。"""
    t = bot.texts.of(it)
    await it.edit_original_response(content=message, embeds=[], view=view(btn(bot, edit_cid, "common.btn_retry", "retry", "primary", t)))


def d_label(d: Draft) -> str:
    """給客服看的類型名稱 (繁中)。"""
    return KIND_LABEL[d.kind]
