//! 解析互動事件與回應的小工具。
use std::collections::HashMap;

use anyhow::{Context, Result};
use serde_json::{json, Value};

use super::rest::Rest;

pub const EPHEMERAL: u64 = 64;

pub fn snowflake(v: &Value) -> Option<u64> {
    v.as_str()?.parse().ok()
}

pub struct Interaction {
    pub id: u64,
    pub app_id: u64,
    pub token: String,
    pub kind: u64,
    pub user_id: u64,
    pub user_name: String,
    pub roles: Vec<u64>,
    pub guild_id: Option<u64>,
    pub channel_id: u64,
    pub message_id: Option<u64>,
    pub data: Value,
}

impl Interaction {
    pub fn parse(d: &Value) -> Result<Self> {
        let user = if d["member"].is_object() { &d["member"]["user"] } else { &d["user"] };
        Ok(Self {
            id: snowflake(&d["id"]).context("id")?,
            app_id: snowflake(&d["application_id"]).context("application_id")?,
            token: d["token"].as_str().context("token")?.to_string(),
            kind: d["type"].as_u64().context("type")?,
            user_id: snowflake(&user["id"]).context("user")?,
            user_name: user["username"].as_str().unwrap_or("user").to_string(),
            roles: d["member"]["roles"].as_array().map(|a| a.iter().filter_map(snowflake).collect()).unwrap_or_default(),
            guild_id: snowflake(&d["guild_id"]),
            channel_id: snowflake(&d["channel_id"]).context("channel_id")?,
            message_id: snowflake(&d["message"]["id"]),
            data: d["data"].clone(),
        })
    }

    pub fn custom_id(&self) -> &str {
        self.data["custom_id"].as_str().unwrap_or_default()
    }

    /// modal 送出值：custom_id -> 元件
    pub fn fields(&self) -> HashMap<String, Value> {
        fn walk(v: &Value, out: &mut HashMap<String, Value>) {
            if let Some(id) = v["custom_id"].as_str() {
                out.insert(id.to_string(), v.clone());
            }
            if v["component"].is_object() {
                walk(&v["component"], out);
            }
            for child in v["components"].as_array().into_iter().flatten() {
                walk(child, out);
            }
        }
        let mut out = HashMap::new();
        for c in self.data["components"].as_array().into_iter().flatten() {
            walk(c, &mut out);
        }
        out
    }

    pub fn text(&self, id: &str) -> String {
        self.fields().get(id).and_then(|c| c["value"].as_str()).unwrap_or_default().trim().to_string()
    }

    /// 上傳的附件 (原始 JSON)
    pub fn files(&self, id: &str) -> Vec<Value> {
        let fields = self.fields();
        let ids = fields.get(id).and_then(|c| c["values"].as_array()).cloned().unwrap_or_default();
        ids.iter()
            .filter_map(|i| i.as_str())
            .filter_map(|i| self.data["resolved"]["attachments"].get(i).cloned())
            .collect()
    }

    pub async fn reply(&self, rest: &Rest, mut data: Value) -> Result<()> {
        data["flags"] = json!(EPHEMERAL);
        data["allowed_mentions"] = json!({"parse": []});
        rest.callback(self.id, &self.token, 4, data).await
    }

    pub async fn say(&self, rest: &Rest, content: &str) -> Result<()> {
        self.reply(rest, json!({"content": content})).await
    }

    /// 取代目前這則訊息 (元件互動用)
    pub async fn update(&self, rest: &Rest, data: Value) -> Result<()> {
        rest.callback(self.id, &self.token, 7, data).await
    }

    pub async fn defer(&self, rest: &Rest) -> Result<()> {
        rest.callback(self.id, &self.token, 5, json!({"flags": EPHEMERAL})).await
    }

    pub async fn modal(&self, rest: &Rest, modal: Value) -> Result<()> {
        rest.callback(self.id, &self.token, 9, modal).await
    }

    pub async fn edit(&self, rest: &Rest, mut body: Value) -> Result<()> {
        // 編輯時要清掉舊元件/內容
        for key in ["content", "embeds", "components"] {
            if body.get(key).is_none() {
                body[key] = if key == "content" { json!("") } else { json!([]) };
            }
        }
        rest.edit_original(self.app_id, &self.token, body).await
    }
}
