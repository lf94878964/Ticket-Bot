from __future__ import annotations

from pathlib import Path

try:
    import tomllib
except ModuleNotFoundError:  # Python < 3.11
    import tomli as tomllib


class Config:
    def __init__(self, raw: dict):
        ch = raw["channels"]
        self.panel = int(ch["panel"])
        self.backend = int(ch["backend"])
        self.no_prefix = [int(x) for x in ch.get("no_prefix", [])]
        self.support_role = int(raw["roles"]["support"])
        self.prefix = str(raw["commands"]["prefix"])
        a = raw["appeal"]
        self.ban_url = a["ban_url"]
        self.window_days = int(a["window_days"])
        self.blocked_keywords = list(a["blocked_keywords"])
        self.max_open_per_type = int(raw["tickets"]["max_open_per_type"])
        self.start_number = int(raw["tickets"].get("start_number", 1))
        comp = raw.get("compensation", {})
        self.main_bot_id = int(comp.get("main_bot_id", 0))
        self.auto_close_seconds = int(comp.get("auto_close_seconds", 30))
        self.suspend_action = raw.get("suspend", {}).get("action", "ticket")
        if self.suspend_action not in ("ticket", "guild", "both"):
            raise ValueError("suspend.action 只能是 ticket / guild / both")
        self.weekly_report = bool(raw.get("report", {}).get("weekly", True))
        # 僅供測試：改連模擬的 Discord
        self.api_base = raw.get("endpoints", {}).get("api")

    @classmethod
    def load(cls, path: Path) -> "Config":
        try:
            raw = tomllib.loads(Path(path).read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise SystemExit(f"讀不到 {path}，請由 config.example.toml 複製一份") from None
        return cls(raw)
