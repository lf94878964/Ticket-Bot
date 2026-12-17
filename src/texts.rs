//! 文字檔載入。外部檔缺少的 key 會退回內建預設值。
use std::path::PathBuf;

use anyhow::{Context, Result};
use serde_json::{json, Value};
use toml::Table;

use crate::discord::components;

const DEFAULT: &str = include_str!("../texts/zh-TW.toml");

pub struct Texts {
    path: PathBuf,
    table: std::sync::RwLock<Table>,
    fallback: Table,
}

impl Texts {
    pub fn load(path: PathBuf) -> Result<Self> {
        let texts = Self { path, table: Default::default(), fallback: DEFAULT.parse()? };
        texts.reload()?;
        Ok(texts)
    }

    pub fn reload(&self) -> Result<()> {
        let table = match std::fs::read_to_string(&self.path) {
            Ok(raw) => raw.parse::<Table>().context("文字檔格式錯誤")?,
            Err(_) => Table::new(),
        };
        *self.table.write().expect("lock") = table;
        Ok(())
    }

    fn lookup(&self, key: &str) -> Option<toml::Value> {
        let (section, name) = key.split_once('.')?;
        let get = |t: &Table| t.get(section)?.get(name).cloned();
        get(&self.table.read().expect("lock")).or_else(|| get(&self.fallback))
    }

    pub fn t(&self, key: &str) -> String {
        self.lookup(key)
            .and_then(|v| v.as_str().map(|s| s.trim_end().to_string()))
            .unwrap_or_else(|| key.to_string())
    }

    pub fn f(&self, key: &str, vars: &[(&str, &str)]) -> String {
        // 單次掃描：代入的使用者內容裡即使有 {x} 也不會被再次替換
        let template = self.t(key);
        let mut out = String::new();
        let mut rest = template.as_str();
        while let Some(start) = rest.find('{') {
            out.push_str(&rest[..start]);
            let tail = &rest[start..];
            let hit = vars.iter().find(|(k, _)| tail[1..].starts_with(k) && tail[1 + k.len()..].starts_with('}'));
            match hit {
                Some((k, v)) => {
                    out.push_str(v);
                    rest = &tail[k.len() + 2..];
                }
                None => {
                    out.push('{');
                    rest = &tail[1..];
                }
            }
        }
        out.push_str(rest);
        out
    }

    pub fn emoji(&self, name: &str) -> Option<Value> {
        parse_emoji(&self.t_or_empty(&format!("emoji.{name}")))
    }

    fn t_or_empty(&self, key: &str) -> String {
        self.lookup(key).and_then(|v| v.as_str().map(str::to_string)).unwrap_or_default()
    }

    fn with_emoji(&self, mut button: Value, emoji: &str) -> Value {
        if let Some(e) = self.emoji(emoji) {
            button["emoji"] = e;
        }
        button
    }

    /// 文字來自 `label_key`，emoji 來自 `[emoji].{emoji}`。
    pub fn button(&self, id: impl Into<String>, label_key: &str, emoji: &str, style: u8) -> Value {
        self.with_emoji(components::button(id, &self.t(label_key), style), emoji)
    }

    pub fn button_text(&self, id: impl Into<String>, label: &str, emoji: &str, style: u8) -> Value {
        self.with_emoji(components::button(id, label, style), emoji)
    }

    pub fn link(&self, url: &str, label_key: &str, emoji: &str) -> Value {
        self.with_emoji(components::link_button(url, &self.t(label_key)), emoji)
    }

    pub fn list(&self, key: &str) -> Vec<String> {
        self.lookup(key)
            .and_then(|v| v.as_array().map(|a| a.iter().filter_map(|x| x.as_str().map(String::from)).collect()))
            .unwrap_or_default()
    }
}

/// 格式不對的值直接忽略，否則 Discord 會拒絕整則訊息。
fn parse_emoji(raw: &str) -> Option<Value> {
    let s = raw.trim();
    if s.is_empty() {
        return None;
    }
    if let Some(inner) = s.strip_prefix('<').and_then(|x| x.strip_suffix('>')) {
        let mut parts = inner.split(':');
        let (kind, name, id) = (parts.next()?, parts.next()?, parts.next()?);
        let ok = matches!(kind, "" | "a") && !name.is_empty() && id.parse::<u64>().is_ok() && parts.next().is_none();
        if ok {
            return Some(json!({"name": name, "id": id, "animated": kind == "a"}));
        }
    } else if !s.is_ascii() && !s.chars().any(|c| c.is_ascii_alphabetic() || c == ':') {
        return Some(json!({"name": s}));
    }
    tracing::warn!("無法辨識的 emoji 設定: {s}");
    None
}

#[cfg(test)]
mod tests {
    use super::parse_emoji;

    #[test]
    fn emoji_formats() {
        assert!(parse_emoji("").is_none());
        assert!(parse_emoji(":smile:").is_none());
        assert!(parse_emoji("abc").is_none());
        assert_eq!(parse_emoji("🎫").unwrap()["name"], "🎫");
        assert_eq!(parse_emoji("1️⃣").unwrap()["name"], "1️⃣");
        let c = parse_emoji("<a:yes:123456789012345678>").unwrap();
        assert_eq!((c["id"].as_str(), c["animated"].as_bool()), (Some("123456789012345678"), Some(true)));
    }
}
