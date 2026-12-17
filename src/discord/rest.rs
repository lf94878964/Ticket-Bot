//! 精簡的 REST 用戶端，含 429 重試。
use std::time::Duration;

use anyhow::{bail, Result};
use reqwest::{multipart, Method, StatusCode};
use serde_json::{json, Value};

#[derive(Clone)]
pub struct Rest {
    pub http: reqwest::Client,
    base: String,
    token: String,
}

#[derive(Clone)]
pub struct Upload {
    pub name: String,
    pub data: Vec<u8>,
}

#[derive(Debug)]
pub struct ApiError {
    pub status: StatusCode,
    pub body: String,
}

impl std::fmt::Display for ApiError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "Discord API {}: {}", self.status, self.body)
    }
}
impl std::error::Error for ApiError {}

pub fn is_not_found(e: &anyhow::Error) -> bool {
    e.downcast_ref::<ApiError>().is_some_and(|a| a.status == StatusCode::NOT_FOUND)
}

/// 所有訊息預設不觸發任何提及，需要提及時由呼叫端明確指定。
fn with_safe_mentions(mut body: Value) -> Value {
    if body.get("allowed_mentions").is_none() {
        body["allowed_mentions"] = json!({"parse": []});
    }
    body
}

impl Rest {
    pub fn new(base: String, token: String) -> Result<Self> {
        let http = reqwest::Client::builder()
            .timeout(Duration::from_secs(60))
            .user_agent("DiscordBot (ticket-bot, 0.1)")
            .build()?;
        Ok(Self { http, base, token })
    }

    async fn send(&self, method: Method, path: &str, body: Option<&Value>, files: &[Upload]) -> Result<Value> {
        for _ in 0..5 {
            let mut req = self
                .http
                .request(method.clone(), format!("{}{path}", self.base))
                .header("Authorization", format!("Bot {}", self.token));
            if !files.is_empty() {
                let mut payload = body.cloned().unwrap_or_else(|| json!({}));
                payload["attachments"] = files.iter().enumerate()
                    .map(|(i, f)| json!({"id": i, "filename": f.name}))
                    .collect();
                let mut form = multipart::Form::new().text("payload_json", payload.to_string());
                for (i, f) in files.iter().enumerate() {
                    let part = multipart::Part::bytes(f.data.clone()).file_name(f.name.clone());
                    form = form.part(format!("files[{i}]"), part);
                }
                req = req.multipart(form);
            } else if let Some(body) = body {
                req = req.json(body);
            }
            let res = req.send().await?;
            let status = res.status();
            let text = res.text().await?;
            if status == StatusCode::TOO_MANY_REQUESTS {
                let wait = serde_json::from_str::<Value>(&text).ok()
                    .and_then(|v| v["retry_after"].as_f64())
                    .unwrap_or(1.0);
                tokio::time::sleep(Duration::from_secs_f64(wait.min(60.0))).await;
                continue;
            }
            if !status.is_success() {
                return Err(ApiError { status, body: text }.into());
            }
            return Ok(if text.is_empty() { Value::Null } else { serde_json::from_str(&text)? });
        }
        bail!("持續被限速: {path}")
    }

    pub async fn get(&self, path: &str) -> Result<Value> {
        self.send(Method::GET, path, None, &[]).await
    }

    pub async fn send_message(&self, channel: u64, body: Value, files: &[Upload]) -> Result<Value> {
        self.send(Method::POST, &format!("/channels/{channel}/messages"), Some(&with_safe_mentions(body)), files).await
    }

    pub async fn edit_message(&self, channel: u64, message: u64, body: Value) -> Result<Value> {
        self.send(Method::PATCH, &format!("/channels/{channel}/messages/{message}"), Some(&with_safe_mentions(body)), &[]).await
    }

    pub async fn create_private_thread(&self, channel: u64, name: &str) -> Result<Value> {
        let body = json!({"name": name, "type": 12, "invitable": false, "auto_archive_duration": 10080});
        self.send(Method::POST, &format!("/channels/{channel}/threads"), Some(&body), &[]).await
    }

    pub async fn thread_from_message(&self, channel: u64, message: u64, name: &str) -> Result<Value> {
        let body = json!({"name": name, "auto_archive_duration": 10080});
        self.send(Method::POST, &format!("/channels/{channel}/messages/{message}/threads"), Some(&body), &[]).await
    }

    pub async fn add_thread_member(&self, thread: u64, user: u64) -> Result<()> {
        self.send(Method::PUT, &format!("/channels/{thread}/thread-members/{user}"), None, &[]).await.map(drop)
    }

    pub async fn remove_thread_member(&self, thread: u64, user: u64) -> Result<()> {
        self.send(Method::DELETE, &format!("/channels/{thread}/thread-members/{user}"), None, &[]).await.map(drop)
    }

    pub async fn modify_channel(&self, channel: u64, body: Value) -> Result<()> {
        self.send(Method::PATCH, &format!("/channels/{channel}"), Some(&body), &[]).await.map(drop)
    }

    pub async fn delete_channel(&self, channel: u64) -> Result<()> {
        self.send(Method::DELETE, &format!("/channels/{channel}"), None, &[]).await.map(drop)
    }

    pub async fn open_dm(&self, user: u64) -> Result<u64> {
        let v = self.send(Method::POST, "/users/@me/channels", Some(&json!({"recipient_id": user.to_string()})), &[]).await?;
        super::interaction::snowflake(&v["id"]).ok_or_else(|| anyhow::anyhow!("DM 頻道缺少 id"))
    }

    pub async fn ban(&self, guild: u64, user: u64) -> Result<()> {
        self.send(Method::PUT, &format!("/guilds/{guild}/bans/{user}"), Some(&json!({})), &[]).await.map(drop)
    }

    pub async fn set_guild_commands(&self, app: u64, guild: u64, commands: Value) -> Result<()> {
        self.send(Method::PUT, &format!("/applications/{app}/guilds/{guild}/commands"), Some(&commands), &[]).await.map(drop)
    }

    pub async fn callback(&self, id: u64, token: &str, kind: u8, data: Value) -> Result<()> {
        let body = json!({"type": kind, "data": data});
        self.send(Method::POST, &format!("/interactions/{id}/{token}/callback"), Some(&body), &[]).await.map(drop)
    }

    pub async fn edit_original(&self, app: u64, token: &str, body: Value) -> Result<()> {
        self.send(Method::PATCH, &format!("/webhooks/{app}/{token}/messages/@original"), Some(&with_safe_mentions(body)), &[]).await.map(drop)
    }
}
