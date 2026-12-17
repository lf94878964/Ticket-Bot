//! 對話紀錄：優先用 Python chat_exporter (版面接近 Discord)，失敗時用簡易 Rust 版。
use std::{path::Path, time::Duration};

use anyhow::{bail, Context, Result};
use serde_json::Value;
use tokio::process::Command;

use crate::{app::App, discord::interaction::snowflake, store::Ticket, util};

pub async fn export(app: &App, t: &Ticket) -> Result<Vec<u8>> {
    let out = app.store.ticket_dir(&t.id).join("transcript.html");
    if let Err(e) = python(app, t, &out).await {
        tracing::warn!("chat_exporter 匯出失敗，改用簡易版: {e:#}");
        std::fs::write(&out, plain(app, t).await?)?;
    }
    Ok(std::fs::read(out)?)
}

async fn python(app: &App, t: &Ticket, out: &Path) -> Result<()> {
    let bin = std::env::var("PYTHON_BIN").unwrap_or_else(|_| "python3".into());
    let mut cmd = Command::new(bin);
    cmd.arg("python/export_transcript.py")
        .args([t.thread_id.to_string(), t.guild_id.to_string()])
        .arg(out)
        .env("DISCORD_TOKEN", &app.token)
        .kill_on_drop(true);
    if app.cfg.endpoints.gateway.is_some() {
        cmd.env("DISCORD_API_BASE", &app.cfg.endpoints.api);
    }
    let res = tokio::time::timeout(Duration::from_secs(180), cmd.output()).await.context("匯出逾時")??;
    if !res.status.success() {
        bail!("{}", String::from_utf8_lossy(&res.stderr));
    }
    Ok(())
}

async fn plain(app: &App, t: &Ticket) -> Result<String> {
    let mut all: Vec<Value> = Vec::new();
    let mut before = String::new();
    loop {
        let page = app.rest.get(&format!("/channels/{}/messages?limit=100{before}", t.thread_id)).await?;
        let page = page.as_array().cloned().unwrap_or_default();
        let Some(last) = page.last().and_then(|m| snowflake(&m["id"])) else { break };
        let done = page.len() < 100;
        all.extend(page);
        before = format!("&before={last}");
        if done { break; }
    }
    all.reverse();
    let mut html = format!("<!doctype html><meta charset=\"utf-8\"><title>{0}</title><h1>{0}</h1>", util::html_escape(&t.id));
    for m in all {
        let mut content = m["content"].as_str().unwrap_or_default().to_string();
        for e in m["embeds"].as_array().into_iter().flatten() {
            content.push('\n');
            content.push_str(e["description"].as_str().unwrap_or_default());
        }
        for a in m["attachments"].as_array().into_iter().flatten() {
            content.push_str(&format!("\n[附件] {}", a["filename"].as_str().unwrap_or("?")));
        }
        html.push_str(&format!("<p><b>{}</b> <small>{}</small><br><span style=\"white-space:pre-wrap\">{}</span></p>",
            util::html_escape(m["author"]["username"].as_str().unwrap_or("?")),
            util::html_escape(m["timestamp"].as_str().unwrap_or("")),
            util::html_escape(&content)));
    }
    Ok(html)
}
