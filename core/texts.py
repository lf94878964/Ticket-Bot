from __future__ import annotations

import logging
import re
from pathlib import Path

import discord

try:
    import tomllib
except ModuleNotFoundError:
    import tomli as tomllib

log = logging.getLogger(__name__)
_VAR = re.compile(r"\{(\w+)\}")


def parse_emoji(raw: str) -> discord.PartialEmoji | None:
    """格式不對的值直接忽略，否則 Discord 會拒絕整則訊息。"""
    s = (raw or "").strip()
    if not s:
        return None
    if s.startswith("<") and s.endswith(">"):
        parts = s[1:-1].split(":")
        if len(parts) == 3 and parts[0] in ("", "a") and parts[1] and parts[2].isdigit():
            return discord.PartialEmoji(name=parts[1], id=int(parts[2]), animated=parts[0] == "a")
    elif not s.isascii() and not any(c.isascii() and (c.isalpha() or c == ":") for c in s):
        return discord.PartialEmoji(name=s)
    log.warning("無法辨識的 emoji 設定: %s", s)
    return None


class Texts:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.table: dict = {}
        self.reload()

    def reload(self) -> None:
        """檔案有錯時丟出例外並保留目前內容。"""
        self.table = tomllib.loads(self.path.read_text(encoding="utf-8"))

    def _get(self, key: str):
        section, _, name = key.partition(".")
        return self.table.get(section, {}).get(name)

    def t(self, key: str) -> str:
        v = self._get(key)
        return v.rstrip() if isinstance(v, str) else key

    def f(self, key: str, **vars) -> str:
        """單次代入：使用者內容裡即使有 {x} 也不會被再次替換。"""
        return _VAR.sub(lambda m: str(vars.get(m.group(1), m.group(0))), self.t(key))

    def list(self, key: str) -> list[str]:
        v = self._get(key)
        return [x for x in v if isinstance(x, str)] if isinstance(v, list) else []

    def emoji(self, name: str | None) -> discord.PartialEmoji | None:
        if not name:
            return None
        v = self._get(f"emoji.{name}")
        return parse_emoji(v) if isinstance(v, str) else None
