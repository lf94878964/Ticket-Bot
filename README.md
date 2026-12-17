# 千恋万花機器人客服單系統

Rust 主體；HTML 對話紀錄由 Python `chat_exporter` 產生（失敗時自動退回 Rust 簡易版）。

## 安裝
需求：Rust、git、Python 3.10+

    pip install -r python/requirements.txt
    cp .env.example .env                 # 填 DISCORD_TOKEN 等
    cp config.example.toml config.toml   # 設定起始編號、主機器人 ID
    cp permissions.example.json permissions.json   # 檢查總管理員名單
    cargo run --release                  # 只編譯極小的 launcher → start.sh 下載最新 Release → 啟動

機器人本體由 GitHub Actions 編譯（推 `v*` tag 觸發），主機開機時 `start.sh` 會下載最新 Release，主機上不需要編譯。
私有 repo 請在 `.env` 設定 `GITHUB_TOKEN`；本機開發請用 `cargo run --release --features bot --bin ticket-bot`，或設 `SKIP_UPDATE=1`。
用 Linux venv 時把 PYTHON_BIN 指到 venv 的 python。

## Discord 端設定（必做）
- **請使用獨立的 Bot 應用程式**。啟動時會覆蓋該應用程式在本伺服器的 slash 指令，與主機器人共用會洗掉原本的。
- Developer Portal 開啟 **Server Members Intent** 與 **Message Content Intent**。
- 面板頻道：Bot 需要 檢視、傳送訊息、嵌入連結、附加檔案、讀取歷史、建立私人討論串、在討論串傳送訊息、管理討論串。
- 面板頻道：一般成員需要「檢視頻道」與「在討論串中傳送訊息」。
- 客服身分組要設為可提及（或給 Bot「提及所有身分組」權限），否則無法被拉進討論串；身分組超過 100 人時 Discord 不會自動拉人。
- 後台頻道：傳送訊息、附加檔案、建立公開討論串、在討論串傳送訊息。
- `suspend.action` 設為 guild/both 時需要「停權成員」權限。

## 權限 (permissions.json)
總管理員 `super_admins`、管理員 `admins`/`admin_roles`、客服 `supports`/`support_roles`。
`actions` 是各動作最低級別，`prefix_min_level` 是前綴指令門檻。ID 建議寫成字串。
手動修改後用 `c>reload`；格式錯誤或 `super_admins` 為空時保留舊設定。`staff add/remove` 指令也寫入此檔。
此檔不進 git。

## 起始編號
`config.toml` 的 `[tickets] start_number`，例如舊機器人到 350 號就填 351。
`c>reload` 立即套用；只會往上調，不會和既有工單撞號。

## Emoji
`texts/zh-TW.toml` 的 `[emoji]`，留空不使用。自訂表符需來自機器人所在的伺服器。

## 批准補償
只有柚子幣、傻幣申請會出現「批准補償申請」按鈕（需管理員）。`[compensation] main_bot_id` 必填。
送出的訊息：

    ### 管理員已批准補償申請
    - 申請：`開單者ID`
    - 種類：`yuzu` 或 `silly`
    - 金額：`數字`

主機器人在同一討論串「發新訊息」回覆：成功需含「已執行補償」與「狀態碼：200」；其他狀態碼視為失敗，可重新批准。
10 分鐘沒有回覆時可重送（先確認是否已入帳）。
成功後詢問開單者，`auto_close_seconds` 秒內沒按按鈕也沒留言就自動關單。

**主機器人端**：請驗證訊息作者是本客服機器人、且討論串的父頻道是面板頻道，才可入帳，否則任何人貼同樣文字都可能領到補償。

## 從前一版升級
`config.toml` 請依新範例重建（人員名單移到 `permissions.json`）；`data/` 可沿用。

## 指令
Slash：`/客服 認領|資訊|發送|加入|移除|交接|關閉`、
`/客服管理 面板|紀錄|停權|解除停權|人員新增|人員移除|人員列表|重載`

前綴 `c>`（指定三個頻道與其討論串、客服單討論串可省略）：
`help panel reload claim info send add remove transfer close history suspend unsuspend staff`

`關閉` / `close` 附原因會直接關單；不附原因會出現確認按鈕。

## 資料
    data/staff.json                    人員、停權名單、面板訊息 ID
    data/ticket/T000001/ticket.json    內容、狀態、評價、問卷、操作紀錄
    data/ticket/T000001/attachments/   開單附件
    data/ticket/T000001/transcript.html
    data/ticket/drafts/                未確認的申請（24 小時後清除）
`data/` 不進 git，請自行備份。

## 修改文字
`texts/zh-TW.toml`，改完用 `c>reload`。注意它在 git 裡：要保留修改請 commit 並 push，否則衝突時會被遠端覆蓋。
申訴流程、補償規則、合作規範目前是**草稿**，上線前請換成正式條文。

## 測試
    cargo test --features bot
    cargo build --features bot && python3 tests/e2e_mock.py   # 模擬 Discord 跑完整流程
