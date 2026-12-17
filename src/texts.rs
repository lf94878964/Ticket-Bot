//! 文字檔載入。外部檔缺少的 key 會退回內建預設值。
use std::path::PathBuf;

use anyhow::{Context, Result};
use toml::Table;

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

    pub fn list(&self, key: &str) -> Vec<String> {
        self.lookup(key)
            .and_then(|v| v.as_array().map(|a| a.iter().filter_map(|x| x.as_str().map(String::from)).collect()))
            .unwrap_or_default()
    }
}
