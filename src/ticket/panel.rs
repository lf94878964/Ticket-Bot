use serde_json::json;

use crate::{app::App, discord::{components::*, interaction::{snowflake, Interaction}, rest::is_not_found}, store::Kind};

/// force = true 一定發新面板；否則優先更新原本那則，避免每次重啟洗版。
pub async fn publish(app: &App, force: bool) -> anyhow::Result<()> {
    let t = &app.texts;
    let body = json!({
        "embeds": [{"title": t.t("panel.title"), "description": t.t("panel.body"), "color": 0x5865F2}],
        "components": [row(vec![
            t.button("panel:appeal", "panel.btn_appeal", "panel_appeal", DANGER),
            t.button("panel:comp", "panel.btn_comp", "panel_comp", SUCCESS),
            t.button("panel:partner", "panel.btn_partner", "panel_partner", PRIMARY),
            t.button("panel:other", "panel.btn_other", "panel_other", SECONDARY),
        ])]
    });
    let channel = app.cfg.channels.panel;
    if let (false, Some(message)) = (force, app.store.staff().await.panel_message_id) {
        match app.rest.edit_message(channel, message, body.clone()).await {
            Ok(_) => return Ok(()),
            Err(e) if is_not_found(&e) => {}
            Err(e) => return Err(e),
        }
    }
    let sent = app.rest.send_message(channel, body, &[]).await?;
    app.store.update_staff(|s| s.panel_message_id = snowflake(&sent["id"])).await
}

/// 停權與開單數量檢查；不通過時回傳要顯示的訊息。
pub async fn blocked_reason(app: &App, user: u64, kind: Kind) -> Option<String> {
    if let Some(s) = app.store.staff().await.suspended.get(&user) {
        return Some(app.texts.f("common.suspended", &[("reason", &s.reason)]));
    }
    let open = app.store.find_tickets(|t| {
        t.opener_id == user && t.kind.group() == kind.group() && t.status != crate::store::Status::Closed
    }).await;
    (open.len() >= app.cfg.tickets.max_open_per_type).then(|| {
        let threads: Vec<String> = open.iter().map(|t| format!("<#{}>", t.thread_id)).collect();
        app.texts.f("common.too_many", &[("threads", &threads.join(" "))])
    })
}

pub async fn clicked(app: &App, it: &Interaction, which: &str) -> anyhow::Result<()> {
    let kind = match which {
        "appeal" => Kind::Appeal,
        "comp" => Kind::Compensation,
        "partner" => Kind::Partnership,
        _ => Kind::Other,
    };
    if let Some(msg) = blocked_reason(app, it.user_id, kind).await {
        return it.say(&app.rest, &msg).await;
    }
    match kind {
        Kind::Appeal => super::appeal::start(app, it).await,
        Kind::Compensation => super::compensation::start(app, it).await,
        Kind::Partnership => super::partnership::start(app, it).await,
        _ => super::other::start(app, it).await,
    }
}
