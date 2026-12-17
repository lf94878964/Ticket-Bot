//! 批准補償 → 發送固定格式訊息給主機器人 → 接收入帳結果。
use std::sync::Arc;

use serde_json::{json, Value};

use crate::{app::App, discord::{components::*, interaction::{snowflake, Interaction}}, store::{ticket::{CompStatus, Compensation}, Status, Ticket}, util};

/// 超過這麼久沒回覆，允許管理員確認後重送。
const RESEND_AFTER: i64 = 600;

/// 與主機器人約定的格式，請勿任意更改。
pub fn request_message(user: u64, currency: &str, amount: u64) -> String {
    format!("### 管理員已批准補償申請\n- 申請：`{user}`\n- 種類：`{currency}`\n- 金額：`{amount}`")
}

/// 回覆訊息的狀態碼；200 必須同時帶有成功標題。
pub fn result_code(content: &str) -> Option<u64> {
    let line = content.lines().find_map(|l| l.split_once("狀態碼").map(|(_, v)| v))?;
    let digits: String = line.trim_start_matches([' ', '：', ':', '*', '`'])
        .chars().take_while(char::is_ascii_digit).collect();
    let code = digits.parse().ok()?;
    (code != 200 || content.contains("已執行補償")).then_some(code)
}

/// 目前不能批准的原因。
fn blocker(t: &Ticket) -> Option<&'static str> {
    match &t.compensation {
        Some(c) if c.status == CompStatus::Done => Some("approve.done"),
        Some(c) if c.status == CompStatus::Pending && util::now() - c.sent_at < RESEND_AFTER => Some("approve.pending"),
        _ => None,
    }
}

async fn check(app: &App, it: &Interaction, id: &str) -> Result<Ticket, String> {
    if !app.allowed(it.user_id, &it.roles, "approve_comp").await {
        return Err(app.texts.t("common.no_permission"));
    }
    if app.cfg.compensation.main_bot_id == 0 {
        return Err(app.texts.t("approve.not_configured"));
    }
    let Some(t) = app.store.ticket(id).await.filter(|t| t.status == Status::Open && t.currency.is_some()) else {
        return Err(app.texts.t("ticket.already_closed"));
    };
    match blocker(&t) {
        Some(key) => Err(app.texts.t(key)),
        None => Ok(t),
    }
}

/// 開 modal 讓管理員確認或修正金額。
pub async fn clicked(app: &App, it: &Interaction, id: &str) -> anyhow::Result<()> {
    let t = match check(app, it, id).await {
        Ok(t) => t,
        Err(msg) => return it.say(&app.rest, &msg).await,
    };
    let amount = t.compensation.as_ref().map(|c| c.amount).or(t.requested_amount).map(|a| a.to_string());
    let label = format!("{}（{}）", app.texts.t("approve.amount"), t.currency.as_deref().unwrap_or("?"));
    let mut parts = vec![input(Input { id: "amount", label: &label, max: 12, value: amount.as_deref(), ..Default::default() })];
    if t.compensation.as_ref().is_some_and(|c| c.status == CompStatus::Pending) {
        parts.insert(0, text_display(&app.texts.t("approve.retry_warning")));
    }
    it.modal(&app.rest, modal(&format!("capprove_m:{id}"), &app.texts.t("approve.modal_title"), parts)).await
}

pub async fn submitted(app: &App, it: &Interaction, id: &str) -> anyhow::Result<()> {
    it.defer(&app.rest).await?;
    let reply = |msg: String| json!({"content": msg});
    if let Err(msg) = check(app, it, id).await {
        return it.edit(&app.rest, reply(msg)).await;
    }
    let text = it.text("amount");
    let Some(amount) = text.parse::<u64>().ok().filter(|&a| a > 0 && text.len() <= 12) else {
        return it.edit(&app.rest, reply(app.texts.t("approve.bad_amount"))).await;
    };
    // 在鎖內再檢查一次，避免兩位管理員同時批准造成重複發放
    let previous = app.store.ticket(id).await.and_then(|t| t.compensation);
    let claimed = app.store.update_ticket(id, |t| {
        if t.status != Status::Open || blocker(t).is_some() { return false; }
        t.compensation = Some(Compensation { status: CompStatus::Pending, amount, approved_by: it.user_id, sent_at: util::now(), code: None });
        t.log(it.user_id, format!("批准補償 {amount}"));
        true
    }).await?;
    let Some(t) = claimed else {
        return it.edit(&app.rest, reply(app.texts.t("approve.pending"))).await;
    };
    // 主機器人要在私密討論串裡才收得到訊息
    let sent = async {
        app.rest.add_thread_member(t.thread_id, app.cfg.compensation.main_bot_id).await?;
        let content = request_message(t.opener_id, t.currency.as_deref().unwrap_or_default(), amount);
        app.rest.send_message(t.thread_id, json!({"content": content}), &[]).await
    }.await;
    if let Err(e) = sent {
        app.store.update_ticket(id, |t| { t.compensation = previous; true }).await?;
        return Err(e);
    }
    super::backend::sync(app, id).await.unwrap_or_else(|e| tracing::error!("後台更新失敗: {e:#}"));
    it.edit(&app.rest, reply(app.texts.t("approve.sent"))).await
}

/// 只接受設定的主機器人，其他人貼同樣文字無效。
pub async fn main_bot_message(app: &Arc<App>, d: &Value) -> anyhow::Result<()> {
    let main_bot = app.cfg.compensation.main_bot_id;
    if main_bot == 0 || snowflake(&d["author"]["id"]) != Some(main_bot) {
        return Ok(());
    }
    let Some(thread) = snowflake(&d["channel_id"]) else { return Ok(()) };
    let Some(code) = result_code(d["content"].as_str().unwrap_or_default()) else { return Ok(()) };
    let Some(ticket) = app.store.by_thread(thread).await else { return Ok(()) };
    let updated = app.store.update_ticket(&ticket.id, |t| {
        if t.status != Status::Open { return false; }
        let Some(c) = t.compensation.as_mut().filter(|c| c.status == CompStatus::Pending) else { return false };
        c.status = if code == 200 { CompStatus::Done } else { CompStatus::Failed };
        c.code = Some(code);
        t.log(main_bot, format!("入帳結果 {code}"));
        true
    }).await?;
    let Some(t) = updated else { return Ok(()) };
    super::backend::sync(app, &t.id).await.unwrap_or_else(|e| tracing::error!("後台更新失敗: {e:#}"));
    if code == 200 {
        super::followup::ask(app, &t).await
    } else {
        let role = app.cfg.roles.support.to_string();
        app.rest.send_message(thread, json!({
            "content": app.texts.f("approve.failed", &[("role", &role), ("code", &code.to_string())]),
            "allowed_mentions": {"roles": [role]},
        }), &[]).await.map(drop)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn protocol() {
        assert_eq!(request_message(5, "silly", 30), "### 管理員已批准補償申請\n- 申請：`5`\n- 種類：`silly`\n- 金額：`30`");
        assert_eq!(result_code("### 已執行補償，系統完成入帳\n- 狀態碼：200"), Some(200));
        assert_eq!(result_code("### 補償執行失敗\n- 狀態碼: `500`"), Some(500));
        assert_eq!(result_code("狀態碼：200"), None);
        assert_eq!(result_code("大家好"), None);
    }
}
