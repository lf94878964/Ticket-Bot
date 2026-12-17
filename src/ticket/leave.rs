//! 開單期間開單者退出伺服器的處理。
use serde_json::json;

use crate::{app::App, discord::{components::*, rest::is_not_found}, store::Status};

pub async fn member_left(app: &App, guild: u64, user: u64) -> anyhow::Result<()> {
    let open = app.store.find_tickets(|t| t.opener_id == user && t.guild_id == guild && t.status == Status::Open).await;
    for t in open {
        // 先標記再發送，避免事件重複時洗版
        if app.store.update_ticket(&t.id, |t| {
            if t.left_notified { return false; }
            t.left_notified = true;
            t.log(user, "退出伺服器");
            true
        }).await?.is_none() {
            continue;
        }
        let x = &app.texts;
        let sent = app.rest.send_message(t.thread_id, json!({
            "content": x.f("ticket.left_notice", &[("user", &user.to_string())]),
            "components": [row(vec![
                x.button(format!("lclose:{}", t.id), "ticket.btn_left_close", "left_close", SECONDARY),
                x.button(format!("lban:{}", t.id), "ticket.btn_left_ban", "left_ban", DANGER),
            ])]
        }), &[]).await;
        if let Err(e) = sent {
            app.store.update_ticket(&t.id, |t| { t.left_notified = false; true }).await?;
            return Err(e);
        }
    }
    Ok(())
}

/// 機器人離線期間退群的人，啟動時補查。
pub async fn reconcile(app: &App) {
    for t in app.store.find_tickets(|t| t.status == Status::Open && !t.left_notified).await {
        match app.rest.get(&format!("/guilds/{}/members/{}", t.guild_id, t.opener_id)).await {
            Err(e) if is_not_found(&e) => {
                if let Err(e) = member_left(app, t.guild_id, t.opener_id).await {
                    tracing::warn!("退群通知失敗: {e:#}");
                }
            }
            _ => {}
        }
    }
}
