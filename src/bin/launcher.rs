//! 啟動入口：git 同步 → 編譯 → 執行機器人。
//! 只 pull 原始碼不重新編譯的話，跑的仍是舊版，所以由這裡負責編譯。
use std::process::Command;

use ticket_bot::git_sync;

fn main() -> anyhow::Result<()> {
    ticket_bot::init_runtime();

    if std::env::var("SKIP_GIT_SYNC").as_deref() != Ok("1") {
        let repo_url = std::env::var("GIT_REPO_URL").ok();
        let branch = std::env::var("GIT_BRANCH").unwrap_or_else(|_| "main".into());
        let token = std::env::var("GITHUB_TOKEN").ok();
        git_sync::sync_with_remote(".".as_ref(), repo_url.as_deref(), &branch, token.as_deref())?;
        println!("✓ Git 已同步至最新遠端版本");
    }

    let binary = std::path::Path::new("target/release").join(format!("ticket-bot{}", std::env::consts::EXE_SUFFIX));
    let built = Command::new("cargo")
        .args(["build", "--release", "--bin", "ticket-bot"])
        .status()
        .map(|s| s.success())
        .unwrap_or(false);
    if !built {
        anyhow::ensure!(binary.exists(), "編譯失敗且沒有舊版執行檔");
        eprintln!("✗ 編譯失敗，改用上一次成功編譯的版本");
    }

    let status = Command::new(binary).status()?;
    std::process::exit(status.code().unwrap_or(1));
}
