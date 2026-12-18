"""入口。託管啟動指令：git pull → 安裝套件 → python app.py

啟動順序：
  1. 讀 .env
  2. 同步 GitHub (衝突時以遠端為主)。必須在 import 專案程式碼之前，才會執行最新版
  3. 載入設定、文字、權限、資料
  4. 啟動機器人
"""
from __future__ import annotations

import logging
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from hosting.env import flag, load_dotenv  # noqa: E402
from hosting.gitsync import GitSyncError, sync  # noqa: E402


def ensure_file(name: str, example: str, env_var: str) -> Path:
    path = Path(os.getenv(env_var) or ROOT / name)
    if not path.exists() and not os.getenv(env_var):
        shutil.copy(ROOT / example, path)
        print(f"! 已由範例建立 {name}，請到檔案管理檢查內容")
    return path


def main() -> None:
    os.chdir(ROOT)
    load_dotenv(ROOT / ".env")
    sys.stdout.reconfigure(line_buffering=True)
    os.environ.setdefault("TZ", "Asia/Taipei")
    if hasattr(__import__("time"), "tzset"):
        __import__("time").tzset()

    if not flag("SKIP_GIT_SYNC"):
        try:
            sync(ROOT, os.getenv("GIT_BRANCH", "main"))
        except GitSyncError as e:
            sys.exit(f"✗ Git 同步失敗:\n{e}")

    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
                        datefmt="%Y-%m-%d %H:%M:%S")
    logging.getLogger("discord").setLevel(logging.WARNING)

    token = os.getenv("DISCORD_TOKEN")
    if not token:
        sys.exit("✗ 缺少 DISCORD_TOKEN，請在檔案管理建立 .env (參考 .env.example)")

    from core.bot import TicketBot
    from core.config import Config
    from core.perms import Permissions
    from core.store import Store
    from core.texts import Texts

    cfg_path = ensure_file("config.toml", "config.example.toml", "CONFIG_PATH")
    perms_path = ensure_file("permissions.json", "permissions.example.json", "PERMISSIONS_PATH")
    cfg = Config.load(cfg_path)
    bot = TicketBot(
        cfg, Texts(ROOT / "texts" / "zh-TW.toml"), Permissions(perms_path),
        Store(Path(os.getenv("DATA_DIR") or ROOT / "data"), cfg.start_number), cfg_path,
    )
    try:
        bot.run(token, log_handler=None)
    except KeyboardInterrupt:
        print("\n✓ 已手動停止")


if __name__ == "__main__":
    main()
