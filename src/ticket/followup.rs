//! 入帳後詢問「還有其他問題嗎」，逾時自動關單。
use std::{sync::Arc, time::Duration};

use serde_json::{json, Value};

use crate::{app::App, discord::{components::*, interaction::{snowflake, Interaction}}, store::{Status, Ticket}, util};

pub async fn ask(app: &Arc<App>, t: &Ticket) -> anyhow::Result<()> {
    let seconds = app.cfg.compensation.auto_close_seconds;
    let x = &app.texts;
    app.rest.send_message(t.thread_id, json!({
        "content": x.f("followup.ask", &[("user", &t.opener_id.to_string()), ("seconds", &seconds.to_string())]),
        "allowed_mentions": {"users": [t.opener_id.to_string()]},
        "components": [row(vec![
            x.button(format!("fu_done:{}", t.id), "followup.btn_done", "followup_done", SUCCESS),
            x.button(format!("fu_more:{}", t.id), "followup.btn_more", "followup_more", SECONDARY),
        ])]
    }), &[]).await?;
    // 訊息送出後才開始計時
    let deadline = util::now() + seconds as i64;
    app.store.update_ticket(&t.id, |t| { t.followup_deadline = Some(deadline); true }).await?;
    start_timer(app.clone(), t.id.clone(), deadline, Duration::from_secs(seconds));
    Ok(())
}

fn start_timer(app: Arc<App>, id: String, deadline: i64, wait: Duration) {
    tokio::spawn(async move {
        tokio::time::sleep(wait).await;
        if let Err(e) = expire(&app, &id, deadline).await {
            tracing::error!("{id} 自動關單失敗: {e:#}");
        }
    });
}

/// 取走期限；只有一方 (按鈕、留言、逾時) 會成功。
async fn claim(app: &App, id: &str, expected: Option<i64>, actor: u64, note: &str) -> anyhow::Result<Option<Ticket>> {
    app.store.update_ticket(id, |t| {
        let matches = expected.is_none_or(|d| t.followup_deadline == Some(d));
        if t.status != Status::Open || t.followup_deadline.is_none() || !matches { return false; }
        t.followup_deadline = None;
        t.log(actor, note);
        true
    }).await
}

async fn expire(app: &App, id: &str, deadline: i64) -> anyhow::Result<()> {
    let bot = app.app_id.get().copied().unwrap_or_default();
    if claim(app, id, Some(deadline), bot, "逾時未回應").await?.is_some() {
        super::close::close(app, id, bot, Some(app.texts.t("followup.reason_timeout"))).await?;
    }
    Ok(())
}

/// 重啟後給開單者一段完整的回應時間。
pub async fn resume(app: &Arc<App>) {
    let wait = Duration::from_secs(app.cfg.compensation.auto_close_seconds);
    for t in app.store.find_tickets(|t| t.status == Status::Open && t.followup_deadline.is_some()).await {
        start_timer(app.clone(), t.id.clone(), t.followup_deadline.unwrap_or_default(), wait);
    }
}

async fn is_opener(app: &App, it: &Interaction, id: &str) -> anyhow::Result<bool> {
    let ok = app.store.ticket(id).await.is_some_and(|t| t.opener_id == it.user_id);
    if !ok {
        it.say(&app.rest, &app.texts.t("followup.only_opener")).await?;
    }
    Ok(ok)
}

pub async fn done(app: &App, it: &Interaction, id: &str) -> anyhow::Result<()> {
    if !is_opener(app, it, id).await? {
        return Ok(());
    }
    if claim(app, id, None, it.user_id, "確認沒有其他問題").await?.is_none() {
        return it.say(&app.rest, &app.texts.t("followup.expired")).await;
    }
    it.say(&app.rest, &app.texts.t("ticket.closing")).await?;
    super::close::close(app, id, it.user_id, Some(app.texts.t("followup.reason_done"))).await.map(drop)
}

pub async fn more(app: &App, it: &Interaction, id: &str) -> anyhow::Result<()> {
    if !is_opener(app, it, id).await? {
        return Ok(());
    }
    if claim(app, id, None, it.user_id, "還有其他問題").await?.is_none() {
        return it.say(&app.rest, &app.texts.t("followup.expired")).await;
    }
    // 移除按鈕後通知客服
    it.update(&app.rest, json!({"components": []})).await?;
    notify_support(app, it.channel_id).await
}

async fn notify_support(app: &App, thread: u64) -> anyhow::Result<()> {
    let role = app.cfg.roles.support.to_string();
    app.rest.send_message(thread, json!({
        "content": app.texts.f("followup.more", &[("role", &role)]),
        "allowed_mentions": {"roles": [role]},
    }), &[]).await.map(drop)
}

/// 開單者直接打字也算回應，不可把正在描述問題的人關掉。
pub async fn opener_message(app: &App, d: &Value) -> anyhow::Result<()> {
    let (Some(thread), Some(user)) = (snowflake(&d["channel_id"]), snowflake(&d["author"]["id"])) else { return Ok(()) };
    let Some(t) = app.store.by_thread(thread).await else { return Ok(()) };
    if t.opener_id == user && claim(app, &t.id, None, user, "留言回應").await?.is_some() {
        notify_support(app, thread).await?;
    }
    Ok(())
}
