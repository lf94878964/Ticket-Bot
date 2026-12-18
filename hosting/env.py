from __future__ import annotations

import os
from pathlib import Path


def load_dotenv(path: Path) -> None:
    """簡易 .env 讀取；既有的環境變數優先。"""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        os.environ.setdefault(key.strip(), value)


def flag(name: str, default: str = "0") -> bool:
    return os.getenv(name, default).strip() == "1"
