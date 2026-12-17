//! Gateway 連線與事件分派。心跳、重連、resume 由 twilight-gateway 處理。
use std::sync::Arc;

use serde_json::Value;
use twilight_gateway::{ConfigBuilder, Intents, Message, Shard, ShardId};
use futures_util::StreamExt as _;

use crate::{app::App, commands, discord::interaction::{snowflake, Interaction}, ticket};

pub async fn run(app: Arc<App>, token: String) -> anyhow::Result<()> {
    let intents = Intents::GUILDS | Intents::GUILD_MEMBERS | Intents::GUILD_MESSAGES | Intents::MESSAGE_CONTENT;
    let mut builder = ConfigBuilder::new(token, intents);
    if let Some(url) = &app.cfg.endpoints.gateway {
        builder = builder.proxy_url(url.clone());
    }
    let mut shard = Shard::with_config(ShardId::ONE, builder.build());

    loop {
        let item = tokio::select! {
            item = shard.next() => item,
            _ = tokio::signal::ctrl_c() => break,
        };
        let Some(item) = item else {
            anyhow::bail!("Gateway 已關閉 (請檢查 Token 與 Privileged Intents 是否開啟)");
        };
        let text = match item {
            Ok(Message::Text(text)) => text,
            Ok(Message::Close(frame)) => {
                tracing::warn!(?frame, "gateway 連線中斷");
                continue;
            }
            Err(e) => {
                tracing::warn!("gateway 錯誤: {e}");
                continue;
            }
        };
        let Ok(mut event) = serde_json::from_str::<Value>(&text) else { continue };
        let Some(kind) = event["t"].as_str().map(String::from) else { continue };
        let data = event["d"].take();
        let app = app.clone();
        tokio::spawn(async move {
            if let Err(e) = dispatch(&app, &kind, data).await {
                tracing::error!("處理 {kind} 失敗: {e:#}");
            }
        });
    }
    Ok(())
}

async fn dispatch(app: &Arc<App>, kind: &str, d: Value) -> anyhow::Result<()> {
    match kind {
        "READY" => {
            tracing::info!("已登入: {}", d["user"]["username"].as_str().unwrap_or("?"));
            if let Some(id) = snowflake(&d["application"]["id"]) {
                app.on_ready(id).await?;
            }
        }
        "INTERACTION_CREATE" => {
            let it = Interaction::parse(&d)?;
            if let Err(e) = route(app, &it).await {
                // 盡量讓使用者知道失敗；若尚未 defer 用 reply，否則用 edit
                let msg = app.texts.t("common.error");
                if it.say(&app.rest, &msg).await.is_err() {
                    it.edit(&app.rest, serde_json::json!({"content": msg})).await.ok();
                }
                return Err(e);
            }
        }
        "MESSAGE_CREATE" => {
            ticket::approve::main_bot_message(app, &d).await?;
            ticket::followup::opener_message(app, &d).await?;
            commands::prefix::handle(app, &d).await?
        }
        "GUILD_MEMBER_REMOVE" => {
            if let (Some(guild), Some(user)) = (snowflake(&d["guild_id"]), snowflake(&d["user"]["id"])) {
                ticket::leave::member_left(app, guild, user).await?;
            }
        }
        "THREAD_DELETE" => {
            if let Some(thread) = snowflake(&d["id"]) {
                app.store.thread_deleted(thread).await?;
            }
        }
        _ => {}
    }
    Ok(())
}

/// custom_id 格式：動作:參數:參數
async fn route(app: &Arc<App>, it: &Interaction) -> anyhow::Result<()> {
    if it.kind == 2 {
        return commands::slash::handle(app, it).await;
    }
    let id = it.custom_id().to_string();
    let mut parts = id.split(':');
    let action = parts.next().unwrap_or_default();
    let arg = parts.next().unwrap_or_default();
    let arg2 = parts.next().unwrap_or_default();
    match action {
        "panel" => ticket::panel::clicked(app, it, arg).await,
        "ap_form" => ticket::appeal::open_modal(app, it, arg).await,
        "ap_modal" => ticket::appeal::submitted(app, it, arg).await,
        "comp_type" => ticket::compensation::type_selected(app, it).await,
        "comp_modal" => ticket::compensation::submitted(app, it, arg).await,
        "pt_form" => ticket::partnership::open_modal(app, it, arg).await,
        "pt_modal" => ticket::partnership::submitted(app, it, arg).await,
        "ot_form" => ticket::other::open_modal(app, it, arg).await,
        "ot_modal" => ticket::other::submitted(app, it, arg).await,
        "comp_edit" => ticket::compensation::edit(app, it, arg).await,
        "confirm" => ticket::open::confirmed(app, it, arg).await,
        "discard" => ticket::open::discarded(app, it, arg).await,
        "close" | "close_yes" | "close_r" | "close_rm" | "lclose" | "lclose_yes" | "lban" | "lban_yes" | "dismiss" => {
            ticket::close::handle(app, it, action, arg).await
        }
        "capprove" => ticket::approve::clicked(app, it, arg).await,
        "capprove_m" => ticket::approve::submitted(app, it, arg).await,
        "fu_done" => ticket::followup::done(app, it, arg).await,
        "fu_more" => ticket::followup::more(app, it, arg).await,
        "rate" => ticket::feedback::rate(app, it, arg, arg2).await,
        "survey" => ticket::feedback::survey_modal(app, it, arg).await,
        "survey_m" => ticket::feedback::survey_submitted(app, it, arg).await,
        _ => Ok(()),
    }
}
