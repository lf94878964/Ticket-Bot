//! 後台頻道的紀錄訊息：每張單一則，狀態改變時就地更新。
use serde_json::{json, Value};

use crate::{app::App, discord::{components::*, interaction::snowflake, rest::{is_not_found, Upload}}, store::{ticket::CompStatus, Status, Ticket}, util};

fn render(app: &App, t: &Ticket) -> Value {
    let status = match t.status { Status::Open => "處理中", Status::Closing => "關閉中", Status::Closed => "已結案" };
    let mention = |u: Option<u64>| u.map_or("無".into(), |u| format!("<@{u}>"));
    let mut fields = vec![
        json!({"name": "開單者", "value": format!("<@{}>\n`{}` {}", t.opener_id, t.opener_id, t.opener_name), "inline": true}),
        json!({"name": "狀態", "value": status, "inline": true}),
        json!({"name": "負責客服", "value": mention(t.assignee), "inline": true}),
        json!({"name": "開單時間", "value": format!("<t:{}:f>", t.created_at), "inline": true}),
    ];
    if let Some(c) = &t.compensation {
        let state = match c.status { CompStatus::Pending => "等待入帳", CompStatus::Done => "已入帳", CompStatus::Failed => "執行失敗" };
        fields.push(json!({"name": "補償", "value": format!("{} {}\n{state}\n批准：<@{}>", c.amount, t.currency.as_deref().unwrap_or("?"), c.approved_by), "inline": true}));
    }
    if let Some(at) = t.closed_at {
        fields.push(json!({"name": "關單", "value": format!("<t:{at}:f>\n{}", mention(t.closed_by)), "inline": true}));
        fields.push(json!({"name": "關單原因", "value": util::truncate(t.close_reason.as_deref().unwrap_or("未填寫"), 1024)}));
        let rating = t.rating.map_or(if t.dm_failed { "無法私訊開單者".into() } else { "尚未評價".into() }, |r| "⭐".repeat(r.into()));
        fields.push(json!({"name": "評價", "value": rating, "inline": true}));
        fields.push(json!({"name": "事後問卷", "value": if t.survey.is_some() { "已填寫 (見下方討論串)" } else { "尚未填寫" }, "inline": true}));
    }
    json!({
        "embeds": [{
            "title": format!("{} {}", t.id, t.kind.label()),
            "color": if t.status == Status::Closed { 0x747F8D } else { 0x57F287 },
            "fields": fields,
        }],
        "components": [row(vec![app.texts.link(
            &format!("https://discord.com/channels/{}/{}", t.guild_id, t.thread_id), "backend.btn_thread", "thread_link")])]
    })
}

pub async fn sync(app: &App, ticket_id: &str) -> anyhow::Result<()> {
    let Some(t) = app.store.ticket(ticket_id).await else { return Ok(()) };
    let channel = app.cfg.channels.backend;
    if let Some(message) = t.log_message_id {
        match app.rest.edit_message(channel, message, render(app, &t)).await {
            Ok(_) => return Ok(()),
            Err(e) if is_not_found(&e) => {} // 被刪掉就重發
            Err(e) => return Err(e),
        }
    }
    let sent = app.rest.send_message(channel, render(app, &t), &[]).await?;
    let id = snowflake(&sent["id"]);
    app.store.update_ticket(ticket_id, |t| { t.log_message_id = id; t.log_thread_id = None; true }).await?;
    Ok(())
}

/// 把對話紀錄檔附在後台頻道。
pub async fn post_transcript(app: &App, t: &Ticket, file: Upload) -> anyhow::Result<()> {
    let mut body = json!({"content": format!("{} 對話紀錄", t.id)});
    if let Some(m) = t.log_message_id {
        body["message_reference"] = json!({"message_id": m.to_string(), "fail_if_not_exists": false});
    }
    app.rest.send_message(app.cfg.channels.backend, body, &[file]).await?;
    Ok(())
}

/// 問卷內容原文貼到紀錄訊息底下的討論串。
pub async fn post_survey(app: &App, ticket_id: &str, text: &str) -> anyhow::Result<()> {
    sync(app, ticket_id).await?;
    let Some(t) = app.store.ticket(ticket_id).await else { return Ok(()) };
    let thread = match (t.log_thread_id, t.log_message_id) {
        (Some(id), _) => id,
        (None, Some(message)) => {
            let v = app.rest.thread_from_message(app.cfg.channels.backend, message, &format!("{ticket_id} 事後問卷")).await?;
            let id = snowflake(&v["id"]).ok_or_else(|| anyhow::anyhow!("討論串缺少 id"))?;
            app.store.update_ticket(ticket_id, |t| { t.log_thread_id = Some(id); true }).await?;
            id
        }
        _ => anyhow::bail!("沒有後台紀錄訊息"),
    };
    let chars: Vec<char> = text.chars().collect();
    for chunk in chars.chunks(2000) {
        app.rest.send_message(thread, json!({"content": chunk.iter().collect::<String>()}), &[]).await?;
    }
    Ok(())
}
