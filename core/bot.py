from __future__ import annotations

import asyncio
import importlib
import logging
import os
from pathlib import Path

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands

from .config import Config
from .perms import Level, Permissions
from .store import Store
from .texts import Texts
from .ui import Route, RouteSelect, roles_of

log = logging.getLogger(__name__)

# 按鈕處理函式靠 import 時註冊；全部都要在啟動時載入，重啟後舊訊息上的按鈕才有效
TICKET_MODULES = ["appeal", "approve", "backend", "closing", "compensation", "feedback", "followup",
                  "leave", "opening", "other", "panel", "partnership", "claim", "stats"]
EXTENSIONS = ["cogs.events", "cogs.staff_commands", "cogs.prefix_commands"]


class TicketBot(commands.Bot):
    guild_id: int
    session: aiohttp.ClientSession

    def __init__(self, cfg: Config, texts: Texts, perms: Permissions, store: Store, cfg_path: Path):
        intents = discord.Intents.default()
        intents.members = True
        intents.message_content = True
        super().__init__(
            command_prefix=self._prefix, intents=intents, help_command=None,
            allowed_mentions=discord.AllowedMentions.none(),  # 需要提及時由呼叫端明確指定
            chunk_guilds_at_startup=False,
        )
        self.cfg, self.texts, self.perms, self.store, self.cfg_path = cfg, texts, perms, store, cfg_path
        self._ready_once = False
        if cfg.api_base:  # 僅供測試：必須在登入前設定
            discord.http.Route.BASE = cfg.api_base
        self.tree.on_error = self._tree_error

    # ── 權限 ─────────────────────────────────────────────
    def level(self, user_id: int, roles: list[int]) -> Level:
        return self.perms.level_of(user_id, roles)

    def allowed(self, user_id: int, roles: list[int], action: str) -> bool:
        return self.level(user_id, roles) >= self.perms.required(action)

    def allowed_it(self, it: discord.Interaction, action: str) -> bool:
        return self.allowed(it.user.id, roles_of(it.user), action)

    # ── 前綴：指定頻道及其討論串、客服單討論串免前綴 ─────
    def _prefix(self, bot, message: discord.Message):
        ch = message.channel
        free = (ch.id in self.cfg.no_prefix or getattr(ch, "parent_id", None) in self.cfg.no_prefix
                or self.store.by_thread(ch.id) is not None)
        return [self.cfg.prefix, ""] if free else [self.cfg.prefix]

    # ── 查詢 ─────────────────────────────────────────────
    async def channel_of(self, channel_id: int):
        return self.get_channel(channel_id) or await self.fetch_channel(channel_id)

    async def roles_in_guild(self, guild_id: int, user_id: int) -> list[int] | None:
        """None = 不在伺服器內。"""
        guild = self.get_guild(guild_id)
        member = guild.get_member(user_id) if guild else None
        if member is None:
            try:
                member = await (guild or await self.fetch_guild(guild_id)).fetch_member(user_id)
            except discord.NotFound:
                return None
        return [r.id for r in member.roles]

    # ── 啟動 ─────────────────────────────────────────────
    async def setup_hook(self) -> None:
        self.session = aiohttp.ClientSession()
        self.add_dynamic_items(Route, RouteSelect)
        for name in TICKET_MODULES:
            importlib.import_module(f"tickets.{name}")
        panel = await self.fetch_channel(self.cfg.panel)
        self.guild_id = panel.guild.id
        for ext in EXTENSIONS:
            await self.load_extension(ext)
        # 只同步到面板所在伺服器 (即時生效)。注意：會覆蓋此應用程式在該伺服器的指令。
        synced = await self.tree.sync(guild=discord.Object(self.guild_id))
        log.info("同步 %d 個 slash 指令", len(synced))

    async def on_ready(self) -> None:
        if self._ready_once:
            return
        self._ready_once = True
        log.info("已登入: %s", self.user)
        from tickets import followup, leave, panel
        await panel.publish(self, force=False)
        await leave.reconcile(self)
        followup.resume(self)
        asyncio.create_task(self._housekeeping())

    async def _housekeeping(self) -> None:
        while True:
            self.store.purge_drafts(24 * 3600)
            try:
                from tickets import stats
                await stats.weekly(self)
            except Exception:
                log.exception("週報發送失敗")
            await asyncio.sleep(3600)

    async def close(self) -> None:
        await super().close()
        if getattr(self, "session", None):
            await self.session.close()

    async def _tree_error(self, it: discord.Interaction, error: app_commands.AppCommandError) -> None:
        log.error("slash 指令失敗", exc_info=error)
        try:
            msg = self.texts.of(it).t("common.error")
            if it.response.is_done():
                await it.edit_original_response(content=msg)
            else:
                await it.response.send_message(msg, ephemeral=True)
        except discord.HTTPException:
            pass