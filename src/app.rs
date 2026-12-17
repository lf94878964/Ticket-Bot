//! 共享狀態與啟動流程。
use std::{path::PathBuf, sync::{Arc, OnceLock}, time::Duration};

use anyhow::{Context, Result};

use crate::{commands, config::Config, discord::{gateway, interaction::snowflake, rest::Rest}, perm::{Level, Permissions}, store::Store, texts::Texts, ticket};

pub struct App {
    pub cfg: Config,
    pub texts: Texts,
    pub rest: Rest,
    pub store: Store,
    pub perms: Permissions,
    pub cfg_path: PathBuf,
    pub token: String,
    pub app_id: OnceLock<u64>,
    pub guild_id: OnceLock<u64>,
}

impl App {
    pub async fn level(&self, user: u64, roles: &[u64]) -> Level {
        self.perms.get().level_of(user, roles)
    }

    pub async fn allowed(&self, user: u64, roles: &[u64], action: &str) -> bool {
        self.level(user, roles).await >= self.perms.get().required(action)
    }

    /// 第一次 READY 時執行一次性工作 (重連不重複)。
    pub async fn on_ready(self: &Arc<Self>, app_id: u64) -> Result<()> {
        if self.app_id.set(app_id).is_err() {
            return Ok(());
        }
        let channel = self.rest.get(&format!("/channels/{}", self.cfg.channels.panel)).await?;
        let guild = snowflake(&channel["guild_id"]).context("面板頻道不在伺服器內")?;
        let _ = self.guild_id.set(guild);
        commands::slash::register(self).await?;
        ticket::panel::publish(self, false).await?;
        ticket::leave::reconcile(self).await;
        ticket::followup::resume(self).await;
        let app = self.clone();
        tokio::spawn(async move {
            loop {
                app.store.purge_drafts(24 * 3600).await;
                tokio::time::sleep(Duration::from_secs(3600)).await;
            }
        });
        Ok(())
    }
}

pub async fn run() -> Result<()> {
    let token = std::env::var("DISCORD_TOKEN").context("缺少 DISCORD_TOKEN")?;
    let cfg_path = std::env::var("CONFIG_PATH").unwrap_or_else(|_| "config.toml".into());
    let data_dir = PathBuf::from(std::env::var("DATA_DIR").unwrap_or_else(|_| "data".into()));
    let cfg = Config::load(cfg_path.as_ref())?;
    let app = Arc::new(App {
        rest: Rest::new(cfg.endpoints.api.clone(), token.clone())?,
        texts: Texts::load("texts/zh-TW.toml".into())?,
        store: Store::open(data_dir, cfg.tickets.start_number)?,
        perms: Permissions::load(std::env::var("PERMISSIONS_PATH").unwrap_or_else(|_| "permissions.json".into()).into())?,
        cfg_path: cfg_path.clone().into(),
        token: token.clone(),
        cfg,
        app_id: OnceLock::new(),
        guild_id: OnceLock::new(),
    });
    gateway::run(app, token).await
}
