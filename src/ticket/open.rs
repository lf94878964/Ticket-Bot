//! 草稿確認 → 開私密討論串。
use serde_json::{json, Value};

use crate::{app::App, discord::{components::*, interaction::{snowflake, Interaction}, rest::Upload}, store::{ticket::Attachment, Draft, Kind, Status, Ticket}, util};

pub const MAX_TOTAL_BYTES: u64 = 8 * 1024 * 1024;

pub fn fields_embed(title: &str, fields: &[(String, String)]) -> Vec<Value> {
    // 單一 embed 欄位上限 1024、總量 6000：長文字改用多個 embed 的 description
    let mut embeds = Vec::new();
    let mut body = format!("**{title}**\n");
    for (name, value) in fields {
        let block = format!("\n**{name}**\n{value}\n");
        if body.chars().count() + block.chars().count() > 4000 {
            embeds.push(json!({"description": body, "color": 0x5865F2}));
            body = String::new();
        }
        body.push_str(&block);
    }
    embeds.push(json!({"description": util::truncate(&body, 4096), "color": 0x5865F2}));
    embeds
}

/// 下載 modal 上傳的附件到草稿資料夾。總量超過上限回傳 None。
/// (ephemeral 附件網址會過期，必須立刻存下來)
pub async fn save_attachments(app: &App, draft: &mut Draft, files: &[Value]) -> anyhow::Result<bool> {
    let total: u64 = files.iter().filter_map(|f| f["size"].as_u64()).sum();
    if files.len() > 10 || total > MAX_TOTAL_BYTES {
        return Ok(false);
    }
    let dir = app.store.draft_dir(&draft.id).join("attachments");
    std::fs::remove_dir_all(&dir).ok();
    std::fs::create_dir_all(&dir)?;
    draft.attachments.clear();
    for (i, f) in files.iter().enumerate() {
        let url = f["url"].as_str().ok_or_else(|| anyhow::anyhow!("附件缺少 url"))?;
        let data = app.rest.http.get(url).send().await?.error_for_status()?.bytes().await?;
        let filename = format!("{i}_{}", util::safe_filename(f["filename"].as_str().unwrap_or("file")));
        std::fs::write(dir.join(&filename), &data)?;
        draft.attachments.push(Attachment { filename, size: data.len() as u64 });
    }
    Ok(true)
}

/// 顯示草稿內容與「確認開單」按鈕 (需先 defer)。
pub async fn show_confirm(app: &App, it: &Interaction, draft: &Draft, confirm_key: &str, edit_id: String, extra: &str) -> anyhow::Result<()> {
    let t = &app.texts;
    let mut fields = draft.fields.clone();
    if !draft.attachments.is_empty() {
        let names: Vec<&str> = draft.attachments.iter().map(|a| a.filename.as_str()).collect();
        fields.push(("附件".into(), names.join("\n")));
    }
    it.edit(&app.rest, json!({
        "content": format!("{}\n{extra}", t.t("common.confirm_hint")),
        "embeds": fields_embed(draft.kind.label(), &fields),
        "components": [row(vec![
            t.button(format!("confirm:{}", draft.id), confirm_key, "confirm_open", SUCCESS),
            t.button(edit_id, "common.btn_edit", "edit", SECONDARY),
            t.button(format!("discard:{}", draft.id), "common.btn_cancel", "cancel", SECONDARY),
        ])]
    })).await
}

/// 填寫內容有誤：保留已輸入的文字，給重新填寫按鈕 (需先 defer)。
pub async fn show_retry(app: &App, it: &Interaction, message: &str, edit_id: String) -> anyhow::Result<()> {
    it.edit(&app.rest, json!({
        "content": message,
        "components": [row(vec![app.texts.button(edit_id, "common.btn_retry", "retry", PRIMARY)])]
    })).await
}

pub async fn discarded(app: &App, it: &Interaction, id: &str) -> anyhow::Result<()> {
    if app.store.take_draft(id, it.user_id).await.is_some() {
        app.store.remove_draft_files(id).await;
    }
    it.update(&app.rest, json!({"content": app.texts.t("common.cancelled"), "embeds": [], "components": []})).await
}

pub async fn confirmed(app: &App, it: &Interaction, id: &str) -> anyhow::Result<()> {
    rest_defer_update(app, it).await?;
    let Some(draft) = app.store.take_draft(id, it.user_id).await else {
        return it.edit(&app.rest, json!({"content": app.texts.t("common.expired")})).await;
    };
    // 送出當下再檢查一次：期限、停權、數量都可能已改變
    let problem = if !draft.ready {
        Some(app.texts.t("common.expired"))
    } else if draft.deadline.is_some_and(|d| util::now() >= d) {
        Some(app.texts.t("appeal.expired_window"))
    } else {
        super::panel::blocked_reason(app, it.user_id, draft.kind).await
    };
    if let Some(msg) = problem {
        app.store.save_draft(draft).await?;
        return it.edit(&app.rest, json!({"content": msg})).await;
    }
    match create(app, it, &draft).await {
        Ok(thread) => {
            app.store.remove_draft_files(id).await;
            it.edit(&app.rest, json!({"content": app.texts.f("common.opened", &[("thread", &thread.to_string())])})).await
        }
        Err(e) => {
            app.store.save_draft(draft).await?;
            Err(e)
        }
    }
}

/// 對元件互動做 deferred update，之後可編輯同一則私密訊息。
async fn rest_defer_update(app: &App, it: &Interaction) -> anyhow::Result<()> {
    app.rest.callback(it.id, &it.token, 6, json!({})).await
}

async fn create(app: &App, it: &Interaction, draft: &Draft) -> anyhow::Result<u64> {
    let ticket_id = app.store.reserve_ticket_id().await;
    let name = util::truncate(&format!("{ticket_id}-{}-{}", draft.kind.label(), it.user_name), 100);
    let thread = app.rest.create_private_thread(app.cfg.channels.panel, &name).await?;
    let thread_id = snowflake(&thread["id"]).ok_or_else(|| anyhow::anyhow!("討論串缺少 id"))?;

    if let Err(e) = fill_thread(app, it, draft, &ticket_id, thread_id).await {
        app.rest.delete_channel(thread_id).await.ok(); // 不留下半套的討論串
        return Err(e);
    }
    Ok(thread_id)
}

async fn fill_thread(app: &App, it: &Interaction, draft: &Draft, ticket_id: &str, thread: u64) -> anyhow::Result<()> {
    let t = &app.texts;
    app.rest.add_thread_member(thread, it.user_id).await?;
    let role = app.cfg.roles.support;
    app.rest.send_message(thread, json!({
        "content": format!("<@&{role}> <@{}>\n{}", it.user_id, t.t("ticket.welcome")),
        "allowed_mentions": {"roles": [role.to_string()], "users": [it.user_id.to_string()]},
    }), &[]).await?;

    let dir = app.store.draft_dir(&draft.id).join("attachments");
    let files: Vec<Upload> = draft.attachments.iter()
        .map(|a| Ok(Upload { name: a.filename.clone(), data: std::fs::read(dir.join(&a.filename))? }))
        .collect::<std::io::Result<_>>()?;
    let embeds = fields_embed(&format!("{} {ticket_id}", draft.kind.label()), &draft.fields);
    let count = embeds.len();
    for (i, embed) in embeds.into_iter().enumerate() {
        // 每則只放一個 embed，避免超過單則訊息 6000 字限制
        let mut body = json!({"embeds": [embed]});
        let last = i + 1 == count;
        if last {
            let mut buttons = vec![
                t.button(format!("close:{ticket_id}"), "ticket.btn_close", "close", DANGER),
                t.button(format!("close_r:{ticket_id}"), "ticket.btn_close_reason", "close_reason", SECONDARY),
            ];
            if draft.input("currency").is_some() {
                buttons.push(t.button(format!("capprove:{ticket_id}"), "approve.btn", "comp_approve", SUCCESS));
            }
            body["components"] = json!([row(buttons)]);
        }
        app.rest.send_message(thread, body, if last { &files } else { &[] }).await?;
    }

    // 附件搬到正式資料夾
    let dest = app.store.ticket_dir(ticket_id).join("attachments");
    std::fs::create_dir_all(&dest)?;
    for a in &draft.attachments {
        std::fs::copy(dir.join(&a.filename), dest.join(&a.filename))?;
    }

    let mut ticket = Ticket {
        id: ticket_id.to_string(), kind: draft.kind, status: Status::Open,
        guild_id: it.guild_id.unwrap_or_default(), opener_id: it.user_id, opener_name: it.user_name.clone(),
        thread_id: thread, created_at: util::now(), fields: draft.fields.clone(),
        attachments: draft.attachments.clone(), participants: vec![], assignee: None,
        closed_by: None, closed_at: None, close_reason: None, rating: None, survey: None,
        log_message_id: None, log_thread_id: None, dm_failed: false, left_notified: false, history: vec![],
        currency: draft.input("currency").map(String::from),
        requested_amount: draft.input("amount").and_then(|a| a.parse().ok()),
        compensation: None, followup_deadline: None,
    };
    ticket.log(it.user_id, "開單");
    if draft.kind == Kind::SpecialAppeal {
        ticket.log(it.user_id, "特殊事由申訴");
    }
    app.store.insert_ticket(ticket.clone()).await?;
    // 後台紀錄失敗不影響開單
    if let Err(e) = super::backend::sync(app, &ticket.id).await {
        tracing::error!("後台紀錄失敗: {e:#}");
    }
    Ok(())
}
