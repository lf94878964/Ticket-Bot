//! git_sync.py 的 Rust 版。差異：token 透過環境變數傳給 git，
//! 不寫進 remote URL (.git/config)，也不會出現在錯誤訊息裡。
use std::{path::Path, process::{Command, Output, Stdio}, time::{Duration, Instant}};

use anyhow::{bail, Context, Result};
use base64::Engine;

const SHORT: Duration = Duration::from_secs(30);
const LONG: Duration = Duration::from_secs(120);

struct Git<'a> {
    dir: &'a Path,
    token: Option<&'a str>,
}

impl Git<'_> {
    fn run(&self, args: &[&str], timeout: Duration) -> Result<Output> {
        let mut cmd = Command::new("git");
        cmd.args(args)
            .current_dir(self.dir)
            .env("GIT_TERMINAL_PROMPT", "0")
            .stdin(Stdio::null())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped());
        if let Some(token) = self.token.map(str::trim).filter(|t| !t.is_empty()) {
            let basic = base64::engine::general_purpose::STANDARD.encode(format!("x-access-token:{token}"));
            cmd.env("GIT_CONFIG_COUNT", "1")
                .env("GIT_CONFIG_KEY_0", "http.https://github.com/.extraheader")
                .env("GIT_CONFIG_VALUE_0", format!("AUTHORIZATION: basic {basic}"));
        }
        let mut child = cmd.spawn().context("無法執行 git")?;
        let start = Instant::now();
        // 本模組執行的指令輸出量小，不會塞滿管線
        while child.try_wait()?.is_none() {
            if start.elapsed() > timeout {
                child.kill().ok();
                bail!("git {} 逾時", args.join(" "));
            }
            std::thread::sleep(Duration::from_millis(50));
        }
        Ok(child.wait_with_output()?)
    }

    fn ok(&self, args: &[&str], timeout: Duration) -> Result<String> {
        let out = self.run(args, timeout)?;
        if !out.status.success() {
            bail!("git {} 失敗:\n{}", args.join(" "), String::from_utf8_lossy(&out.stderr));
        }
        Ok(String::from_utf8_lossy(&out.stdout).trim().to_string())
    }
}

pub fn sync_with_remote(dir: &Path, repo_url: Option<&str>, branch: &str, token: Option<&str>) -> Result<()> {
    let git = Git { dir, token };
    let remote_ref = format!("origin/{branch}");

    if !dir.join(".git").is_dir() {
        let url = repo_url.context("目前不是 git repository，且未設定 GIT_REPO_URL")?;
        std::fs::create_dir_all(dir)?;
        git.ok(&["init"], SHORT)?;
        git.ok(&["remote", "add", "origin", url.trim()], SHORT)?;
        git.ok(&["fetch", "origin", branch], LONG)?;
        // -f：目錄內已有同名原始碼時以遠端為準 (忽略清單內的檔案不受影響)
        git.ok(&["checkout", "-f", "-B", branch, &remote_ref], SHORT)?;
    } else {
        git.ok(&["fetch", "origin", branch], LONG)?;
        let merge = git.run(&["merge", &remote_ref, "--no-edit"], SHORT)?;
        if !merge.status.success() {
            tracing::warn!("合併衝突，放棄本地變更，以遠端為主:\n{}{}",
                String::from_utf8_lossy(&merge.stdout), String::from_utf8_lossy(&merge.stderr));
            git.run(&["merge", "--abort"], SHORT)?;
            git.ok(&["reset", "--hard", &remote_ref], SHORT)?;
            git.ok(&["clean", "-fd"], SHORT)?; // 尊重 .gitignore，不會刪 data/ 與 .env
        }
    }
    tracing::info!("目前 HEAD: {}", git.ok(&["rev-parse", "--short", "HEAD"], SHORT)?);
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn git(dir: &Path, args: &[&str]) {
        let ok = Command::new("git").current_dir(dir)
            .args(["-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"])
            .args(args).output().unwrap().status.success();
        assert!(ok, "git {args:?}");
    }

    #[test]
    fn clone_then_remote_wins_on_conflict_and_keeps_data() {
        let tmp = std::env::temp_dir().join(format!("ticket-sync-{}", std::process::id()));
        let (up, local) = (tmp.join("up"), tmp.join("local"));
        std::fs::create_dir_all(&up).unwrap();
        std::fs::create_dir_all(local.join("data")).unwrap();
        std::fs::write(local.join("data/keep.json"), "{}").unwrap();
        git(&up, &["init", "-b", "main"]);
        std::fs::write(up.join(".gitignore"), "/data/\n").unwrap();
        std::fs::write(up.join("a.txt"), "v1").unwrap();
        git(&up, &["add", "."]);
        git(&up, &["commit", "-m", "1"]);
        let url = up.to_str().unwrap();

        sync_with_remote(&local, Some(url), "main", None).unwrap();
        std::fs::write(local.join("a.txt"), "local edit").unwrap();
        std::fs::write(up.join("a.txt"), "v2").unwrap();
        git(&up, &["commit", "-am", "2"]);
        sync_with_remote(&local, Some(url), "main", None).unwrap();

        assert_eq!(std::fs::read_to_string(local.join("a.txt")).unwrap(), "v2");
        assert!(local.join("data/keep.json").exists());
        std::fs::remove_dir_all(tmp).ok();
    }
}
