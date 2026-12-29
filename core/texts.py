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


DEFAULT_LANG = "zh-TW"
LANGS = ("zh-TW", "zh-CN", "ja", "en")


def lang_of(source) -> str:
    """互動物件或語言代碼 → 支援的語言。沒有語言資訊用繁中，其他未支援語言用英文。"""
    raw = str(getattr(source, "locale", source) or "")
    if not raw:
        return DEFAULT_LANG
    if raw.startswith("zh"):
        return "zh-CN" if raw.endswith("CN") else "zh-TW"
    return "ja" if raw.startswith("ja") else "en"


class _View:
    """某一種語言的文字；缺少的 key 退回繁中。emoji 只讀繁中檔。"""

    def __init__(self, root: "Texts", lang: str):
        self.root, self.lang = root, lang

    def _get(self, key: str):
        section, _, name = key.partition(".")
        for table in (self.root.tables.get(self.lang, {}), self.root.table):
            v = table.get(section, {}).get(name)
            if v is not None:
                return v
        return None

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
        v = self.root.table.get("emoji", {}).get(name)
        return parse_emoji(v) if isinstance(v, str) else None

    def fields(self, fields: list) -> list[tuple[str, str]]:
        """草稿欄位 (名稱 key, 值) → 此語言的文字。值為 dict 代表需要翻譯，str 為使用者內容。"""
        out = []
        for name, value in fields:
            if isinstance(value, dict):
                if "keys" in value:
                    value = "\n".join(self.t(k) for k in value["keys"])
                elif "item" in value:
                    key, index = value["item"]
                    value = self.list(key)[index]
                else:
                    value = self.f(value["key"], **value["vars"])
            out.append((self.t(name), value))
        return out


class Texts(_View):
    """本身是繁中 (客服端訊息一律使用)；of() 取得開單者語言。"""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.table: dict = {}
        self.tables: dict = {}
        super().__init__(self, DEFAULT_LANG)
        self.reload()

    def reload(self) -> None:
        """任一檔案有錯時丟出例外並保留目前內容。"""
        table = tomllib.loads(self.path.read_text(encoding="utf-8"))
        tables = {}
        for lang in LANGS[1:]:
            p = self.path.with_name(f"{lang}.toml")
            if p.is_file():
                tables[lang] = tomllib.loads(p.read_text(encoding="utf-8"))
        self.table, self.tables = table, tables

    def of(self, source) -> _View:
        return _View(self, lang_of(source))
