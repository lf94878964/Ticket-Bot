//! 關單：確認 → 移出開單者 → 匯出紀錄 → 後台 + 私訊 → 封存。
use std::sync::Arc;

use serde_json::json;

use crate::{app::App, config::SuspendAction, discord::{components::*, interaction::Interaction, rest::Upload}, store::{Status, Ticket}, util};

pub async fn handle(app: &Arc<App>, it: &Interaction, action: &str, id: &str) -> anyhow::Result<()> {
    let t = &app.texts;
    if action == "dismiss" {
        return it.update(&app.rest, json!({"content": t.t("common.cancelled"), "components": []})).await;
    }
    let perm = if action.starts_with("lban") { "left_suspend" } else { "close" };
    if !app.allowed(it.user_id, &it.roles, perm).await {
        return it.say(&app.rest, &t.t("common.no_permission")).await;
    }
    let Some(ticket) = app.store.ticket(id).await.filter(|x| x.status == Status::Open) else {
        return it.say(&app.rest, &t.t("ticket.already_closed")).await;
    };
    let confirm = |yes: String, text: String| json!({
        "content": text,
        "components": [row(vec![
            t.button(yes, "ticket.btn_confirm", "confirm", DANGER),
            t.button("dismiss", "common.btn_cancel", "cancel", SECONDARY),
        ])]
    });
    match action {
        "close" => it.reply(&app.rest, confirm(format!("close_yes:{id}"), t.t("ticket.confirm_close"))).await,
        "lclose" => it.reply(&app.rest, confirm(format!("lclose_yes:{id}"), t.t("ticket.confirm_close"))).await,
        "lban" => it.reply(&app.rest, confirm(format!("lban_yes:{id}"), t.t("ticket.confirm_ban"))).await,
        "close_r" => {
            let body = modal(&format!("close_rm:{id}"), &t.t("ticket.close_modal_title"), vec![
                input(Input { id: "reason", label: &t.t("ticket.close_reason"), paragraph: true, max: 1000, ..Default::default() }),
            ]);
            it.modal(&app.rest, body).await
        }
        _ => {
            let reason = match action {
                "close_rm" => Some(it.text("reason")),
                "lban_yes" => Some(t.t("ticket.left_ban_reason")),
                "lclose_yes" => Some("開單者已退出伺服器".to_string()),
                _ => None,
            };
            it.say(&app.rest, &t.t("ticket.closing")).await?;
            if action == "lban_yes" {
                suspend_opener(app, &ticket, it.user_id).await?;
            }
            close(app, id, it.user_id, reason).await.map(drop)
        }
    }
}

async fn suspend_opener(app: &App, t: &Ticket, by: u64) -> anyhow::Result<()> {
    let reason = app.texts.t("ticket.left_ban_reason");
    let mode = app.cfg.suspend.action;
    if mode != SuspendAction::Guild {
        app.store.suspend(t.opener_id, by, &reason).await?;
    }
    if mode != SuspendAction::Ticket {
        app.rest.ban(t.guild_id, t.opener_id).await?;
    }
    app.store.update_ticket(&t.id, |x| { x.log(by, format!("停權開單者: {reason}")); true }).await?;
    Ok(())
}

/// 回傳 false 代表該單不是開啟中 (避免重複關單)。
pub async fn close(app: &App, id: &str, by: u64, reason: Option<String>) -> anyhow::Result<bool> {
    let claimed = app.store.update_ticket(id, |t| {
        if t.status != Status::Open { return false; }
        t.status = Status::Closing;
        true
    }).await?;
    let Some(ticket) = claimed else { return Ok(false) };

    match finish(app, &ticket, by, reason).await {
        Ok(()) => Ok(true),
        Err(e) => {
            // 讓客服可以再按一次
            app.store.update_ticket(id, |t| {
                if t.status != Status::Closing { return false; }
                t.status = Status::Open;
                true
            }).await?;
            Err(e)
        }
    }
}

async fn finish(app: &App, ticket: &Ticket, by: u64, reason: Option<String>) -> anyhow::Result<()> {
    // 開單者已退群時移除會失敗，屬正常
    if let Err(e) = app.rest.remove_thread_member(ticket.thread_id, ticket.opener_id).await {
        tracing::warn!("移出開單者失敗: {e}");
    }
    let html = super::transcript::export(app, ticket).await?;
    let file = Upload { name: format!("{}.html", ticket.id), data: html };

    let closed = app.store.update_ticket(&ticket.id, |t| {
        t.status = Status::Closed;
        t.closed_at = Some(util::now());
        t.closed_by = Some(by);
        t.close_reason = reason;
        t.log(by, "關單");
        true
    }).await?.ok_or_else(|| anyhow::anyhow!("紀錄遺失"))?;

    // 以下任一步失敗都不回滾：紀錄檔已存在 data/，單子已結案
    super::backend::sync(app, &closed.id).await.unwrap_or_else(|e| tracing::error!("後台更新失敗: {e:#}"));
    if let Some(latest) = app.store.ticket(&closed.id).await {
        super::backend::post_transcript(app, &latest, file.clone()).await
            .unwrap_or_else(|e| tracing::error!("後台紀錄檔傳送失敗: {e:#}"));
    }
    if let Err(e) = super::feedback::send_dm(app, &closed, file).await {
        tracing::warn!("私訊開單者失敗: {e:#}");
        app.store.update_ticket(&closed.id, |t| { t.dm_failed = true; true }).await?;
        super::backend::sync(app, &closed.id).await.ok();
    }
    // 必須是最後一步：之後任何發到討論串的訊息都會讓它重新開啟
    lock_and_archive(app, &closed).await;
    Ok(())
}

async fn lock_and_archive(app: &App, t: &Ticket) {
    let body = json!({"locked": true, "archived": true});
    let mut last = None;
    for attempt in 0..3u64 {
        match app.rest.modify_channel(t.thread_id, body.clone()).await {
            Ok(()) => return,
            Err(e) => last = Some(e),
        }
        tokio::time::sleep(std::time::Duration::from_secs(attempt + 1)).await;
    }
    let e = last.map(|e| e.to_string()).unwrap_or_default();
    tracing::error!("鎖定/封存討論串失敗: {e}");
    app.rest.send_message(app.cfg.channels.backend, json!({
        "content": format!("{} 無法鎖定並關閉討論串 <#{}>，請確認機器人有「管理討論串」權限。", t.id, t.thread_id)
    }), &[]).await.ok();
}
