//! 私訊評分與事後問卷。按鈕永久有效 (狀態存在紀錄檔)，各限一次。
use serde_json::json;

use crate::{app::App, discord::{components::*, interaction::Interaction, rest::Upload}, store::{Status, Ticket}};

pub async fn send_dm(app: &App, t: &Ticket, transcript: Upload) -> anyhow::Result<()> {
    let dm = app.rest.open_dm(t.opener_id).await?;
    // 沒設定 emoji 時改用文字，按鈕才看得懂
    let unit = if app.texts.emoji("rate").is_some() { "" } else { "星" };
    let stars = (1..=5).map(|n| app.texts.button_text(format!("rate:{}:{n}", t.id), &format!("{n}{unit}"), "rate", SECONDARY)).collect();
    let content = app.texts.f("feedback.dm", &[
        ("id", &t.id), ("kind", t.kind.label()),
        ("reason", &crate::util::truncate(t.close_reason.as_deref().unwrap_or("未填寫"), 1000)),
    ]);
    app.rest.send_message(dm, json!({"content": content, "components": [row(stars)]}), &[transcript]).await?;
    Ok(())
}

fn owned_closed(t: &Ticket, user: u64) -> bool {
    t.opener_id == user && t.status == Status::Closed
}

pub async fn rate(app: &App, it: &Interaction, id: &str, stars: &str) -> anyhow::Result<()> {
    let Some(n) = stars.parse::<u8>().ok().filter(|n| (1..=5).contains(n)) else { return Ok(()) };
    let updated = app.store.update_ticket(id, |t| {
        if !owned_closed(t, it.user_id) || t.rating.is_some() { return false; }
        t.rating = Some(n);
        t.log(it.user_id, format!("評價 {n} 星"));
        true
    }).await?;
    if updated.is_none() {
        return it.say(&app.rest, &app.texts.t("feedback.used")).await;
    }
    it.update(&app.rest, json!({
        "content": app.texts.f("feedback.rated", &[("stars", &"⭐".repeat(n.into()))]),
        "components": [row(vec![app.texts.button(format!("survey:{id}"), "feedback.btn_survey", "survey", PRIMARY)])]
    })).await?;
    super::backend::sync(app, id).await
}

pub async fn survey_modal(app: &App, it: &Interaction, id: &str) -> anyhow::Result<()> {
    let t = &app.texts;
    if !app.store.ticket(id).await.is_some_and(|x| owned_closed(&x, it.user_id) && x.survey.is_none()) {
        return it.say(&app.rest, &t.t("feedback.used")).await;
    }
    it.modal(&app.rest, modal(&format!("survey_m:{id}"), &t.t("feedback.modal_title"), vec![
        input(Input { id: "survey", label: &t.t("feedback.question"), paragraph: true, max: 2000, ..Default::default() }),
    ])).await
}

pub async fn survey_submitted(app: &App, it: &Interaction, id: &str) -> anyhow::Result<()> {
    // 保留原文 (不 trim)
    let text = it.fields().get("survey").and_then(|c| c["value"].as_str().map(String::from)).unwrap_or_default();
    let updated = app.store.update_ticket(id, |t| {
        if !owned_closed(t, it.user_id) || t.survey.is_some() { return false; }
        t.survey = Some(text.clone());
        t.log(it.user_id, "填寫事後問卷");
        true
    }).await?;
    if updated.is_none() {
        return it.say(&app.rest, &app.texts.t("feedback.used")).await;
    }
    // 移除按鈕
    it.update(&app.rest, json!({"content": app.texts.t("feedback.done"), "components": []})).await?;
    super::backend::post_survey(app, id, &text).await?;
    super::backend::sync(app, id).await
}
