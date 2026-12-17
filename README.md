# 千恋万花機器人客服單系統

Rust 主體；HTML 對話紀錄由 Python `chat_exporter` 產生（失敗時自動退回 Rust 簡易版）。

## 安裝
需求：Rust、git、Python 3.10+

    pip install -r python/requirements.txt
    cp .env.example .env                 # 填 DISCORD_TOKEN 等
    cp config.example.toml config.toml   # 檢查總管理員名單
    cargo run --release                  # git 同步 → 編譯 → 啟動

程式要放在你的 GitHub repo 裡（或空目錄並設定 GIT_REPO_URL）。
本機開發請設 `SKIP_GIT_SYNC=1`，否則衝突時本地修改會被遠端覆蓋、未追蹤且未忽略的檔案會被刪除。
用 Linux venv 時把 PYTHON_BIN 指到 venv 的 python。

## Discord 端設定（必做）
- **請使用獨立的 Bot 應用程式**。啟動時會覆蓋該應用程式在本伺服器的 slash 指令，與主機器人共用會洗掉原本的。
- Developer Portal 開啟 **Server Members Intent** 與 **Message Content Intent**。
- 面板頻道：Bot 需要 檢視、傳送訊息、嵌入連結、附加檔案、讀取歷史、建立私人討論串、在討論串傳送訊息、管理討論串。
- 面板頻道：一般成員需要「檢視頻道」與「在討論串中傳送訊息」。
- 客服身分組要設為可提及（或給 Bot「提及所有身分組」權限），否則無法被拉進討論串；身分組超過 100 人時 Discord 不會自動拉人。
- 後台頻道：傳送訊息、附加檔案、建立公開討論串、在討論串傳送訊息。
- `suspend.action` 設為 guild/both 時需要「停權成員」權限。

## 權限
| 級別 | 來源 | 預設可做 |
|---|---|---|
| 總管理員 | config `super_admins` | 全部，含前綴指令 |
| 管理員 | config、身分組、`人員新增` | 客服功能 + 移除、交接、查紀錄、停權 |
| 客服 | 客服身分組、config、`人員新增` | 認領、資訊、發送、加入、關單、退群停權 |

各動作門檻在 `config.toml` 的 `[permissions]`。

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
    cargo test
    cargo build && python3 tests/e2e_mock.py   # 模擬 Discord 跑完整流程
