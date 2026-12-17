use std::path::Path;

use anyhow::{Context, Result};
use serde::Deserialize;

#[derive(Debug, Deserialize, Clone)]
pub struct Config {
    pub channels: Channels,
    pub roles: Roles,
    pub commands: CommandCfg,
    pub compensation: CompensationCfg,
    pub appeal: AppealCfg,
    pub tickets: TicketCfg,
    pub suspend: SuspendCfg,
    /// 僅供測試：改連到模擬的 Discord
    #[serde(default)]
    pub endpoints: Endpoints,
}

#[derive(Debug, Deserialize, Clone)]
pub struct Channels { pub panel: u64, pub backend: u64, pub no_prefix: Vec<u64> }
#[derive(Debug, Deserialize, Clone)]
pub struct Roles { pub support: u64 }
#[derive(Debug, Deserialize, Clone)]
pub struct CommandCfg { pub prefix: String }
#[derive(Debug, Deserialize, Clone)]
pub struct AppealCfg { pub ban_url: String, pub window_days: i64, pub blocked_keywords: Vec<String> }
#[derive(Debug, Deserialize, Clone)]
pub struct TicketCfg { pub max_open_per_type: usize, #[serde(default)] pub start_number: u64 }
#[derive(Debug, Deserialize, Clone)]
pub struct CompensationCfg { pub main_bot_id: u64, pub auto_close_seconds: u64 }
#[derive(Debug, Deserialize, Clone, Copy, PartialEq)]
#[serde(rename_all = "lowercase")]
pub enum SuspendAction { Ticket, Guild, Both }
#[derive(Debug, Deserialize, Clone)]
pub struct SuspendCfg { pub action: SuspendAction }
#[derive(Debug, Deserialize, Clone)]
#[serde(default)]
pub struct Endpoints { pub api: String, pub gateway: Option<String> }

impl Default for Endpoints {
    fn default() -> Self {
        Self { api: "https://discord.com/api/v10".into(), gateway: None }
    }
}

impl Config {
    pub fn load(path: &Path) -> Result<Self> {
        let raw = std::fs::read_to_string(path)
            .with_context(|| format!("讀不到 {}，請由 config.example.toml 複製一份", path.display()))?;
        toml::from_str(&raw).context("config 格式錯誤")
    }
}
