"""權限：permissions.json，手動修改後用 c>reload 套用。"""
from __future__ import annotations

import json
from enum import IntEnum
from pathlib import Path

from .util import write_json


class Level(IntEnum):
    NONE = 0
    SUPPORT = 1
    ADMIN = 2
    SUPER = 3

    @property
    def label(self) -> str:
        return {0: "一般使用者", 1: "客服", 2: "管理員", 3: "總管理員"}[int(self)]


# permissions.json 沒寫到的新動作用這裡的預設，舊設定檔不用修改
_DEFAULT_ACTIONS = {"stats": Level.ADMIN, "reply_manage": Level.ADMIN}

_ID_LISTS = ("super_admins", "admins", "supports", "admin_roles", "support_roles")
_KNOWN = set(_ID_LISTS) | {"prefix_min_level", "actions"}


def _parse_level(v: str) -> Level:
    try:
        return Level[str(v).upper()]
    except KeyError:
        raise ValueError(f"未知的級別: {v}") from None


def _read(path: Path) -> dict:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise FileNotFoundError(f"讀不到 {path}，請由 permissions.example.json 複製一份") from None
    unknown = set(raw) - _KNOWN
    if unknown:
        raise ValueError(f"permissions.json 有未知欄位: {sorted(unknown)}")
    data = {k: [int(x) for x in raw.get(k, [])] for k in _ID_LISTS}
    if not data["super_admins"]:
        raise ValueError("super_admins 不可為空，否則沒有人能管理機器人")
    data["prefix_min_level"] = _parse_level(raw["prefix_min_level"])
    data["actions"] = {k: _parse_level(v) for k, v in raw.get("actions", {}).items()}
    return data


class Permissions:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.data = _read(self.path)

    def reload(self) -> None:
        """檔案有錯時丟出例外並保留目前設定。"""
        self.data = _read(self.path)

    def level_of(self, user: int, roles: list[int]) -> Level:
        d = self.data
        if user in d["super_admins"]:
            return Level.SUPER
        if user in d["admins"] or any(r in d["admin_roles"] for r in roles):
            return Level.ADMIN
        if user in d["supports"] or any(r in d["support_roles"] for r in roles):
            return Level.SUPPORT
        return Level.NONE

    def required(self, action: str) -> Level:
        return self.data["actions"].get(action, _DEFAULT_ACTIONS.get(action, Level.SUPER))

    @property
    def prefix_min_level(self) -> Level:
        return self.data["prefix_min_level"]

    def update(self, fn) -> None:
        """指令修改：先重讀檔案再寫回，才不會蓋掉手動編輯的內容。"""
        d = _read(self.path)
        fn(d)
        out = {k: [str(x) for x in d[k]] for k in _ID_LISTS}
        out["prefix_min_level"] = d["prefix_min_level"].name.lower()
        out["actions"] = {k: v.name.lower() for k, v in d["actions"].items()}
        write_json(self.path, out)
        self.data = d
