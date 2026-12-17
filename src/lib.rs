#![cfg(feature = "bot")]

pub mod app;
pub mod banlist;
pub mod commands;
pub mod config;
pub mod discord;
pub mod git_sync;
pub mod perm;
pub mod store;
pub mod texts;
pub mod ticket;
pub mod util;

/// 兩個執行檔共用的初始化。
pub fn init_runtime() {
    dotenvy::dotenv().ok();
    let filter = tracing_subscriber::EnvFilter::try_from_default_env()
        .unwrap_or_else(|_| "info".into());
    tracing_subscriber::fmt().with_env_filter(filter).init();
}
