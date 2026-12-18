# 千恋万花機器人客服單系統 (discord.py 版)

## 託管啟動
啟動指令不用改（git pull → pip install -r $REQUIREMENTS_FILE → python app.py）。
面板變數 `REQUIREMENTS_FILE` 設為 `requirements.txt`。

1. 專案放進 GitHub repo。`.env` 建立（參考 `.env.example`，至少 `DISCORD_TOKEN`；私有 repo 加 `GITHUB_TOKEN`）。
2. 第一次啟動會由範例建立 `config.toml`、`permissions.json`，請檢查：起始編號 `start_number`、`main_bot_id`、總管理員名單。
3. `app.py` 會先同步 GitHub（衝突時以遠端為主，`data/`、`.env`、`config.toml`、`permissions.json` 被忽略不受影響），再啟動機器人。

## Discord 端設定
- 使用獨立的 Bot 應用程式（啟動時會覆蓋該 Bot 在本伺服器的 slash 指令）。
- Developer Portal 開啟 Server Members Intent、Message Content Intent。
- 面板頻道：檢視、傳送訊息、嵌入連結、附加檔案、讀取歷史、建立私人討論串、在討論串傳送訊息、管理討論串。
- 客服身分組需可提及；後台頻道需可傳送訊息、附加檔案、建立公開討論串。

## 設定檔
- `config.toml`：頻道、身分組、起始編號、主機器人 ID、停權方式
- `permissions.json`：總管理員 / 管理員 / 客服與各動作門檻，改完 `c>reload`
- `texts/zh-TW.toml`：所有文字與按鈕 emoji（`[emoji]`，留空不用），改完 `c>reload`

## 補償批准
只有柚子幣、傻幣會有「批准補償申請」按鈕。批准後在討論串發送：

    ### 管理員已批准補償申請
    - 申請：`開單者ID`
    - 種類：`yuzu` 或 `silly`
    - 金額：`數字`

主機器人在同討論串回覆 `### 已執行補償，系統完成入帳` 與 `- 狀態碼：200` 視為成功，其他狀態碼為失敗（可重新批准）。
成功後詢問開單者，`auto_close_seconds` 秒內沒回應自動關單。
**主機器人端務必驗證訊息作者是本客服機器人，且在客服單討論串內。**

## 指令
Slash：`/客服 認領|資訊|發送|加入|移除|交接|關閉`、`/客服管理 面板|紀錄|停權|解除停權|人員新增|人員移除|人員列表|重載`
前綴 `c>`：`help panel reload claim info send add remove transfer close history suspend unsuspend staff`
（指定頻道、其討論串、客服單討論串可省略前綴）

## 資料
`data/staff.json`、`data/ticket/T000351/{ticket.json,attachments/,transcript.html}`。`data/` 不進 git，請自行備份。

## 測試
`python3 -m pytest tests/test_units.py`（單元測試）。
`tests/e2e_mock.py` 是模擬 Discord 的整合測試，尚未跑通（見交付說明），不影響機器人運作。
