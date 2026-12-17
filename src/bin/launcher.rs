//! 啟動入口（純標準庫，沒有任何依賴，幾秒鐘就能編完）。
//!
//! 託管主機的啟動指令是寫死的 `cargo run --release`，所以這個程式只負責把工作交給 start.sh：
//! start.sh 會從 GitHub Release 下載最新編譯好的 ticket-bot 並啟動，主機上完全不需要編譯機器人。
use std::process::Command;

fn main() {
    let mut cmd = Command::new("bash");
    cmd.arg("start.sh");

    // Unix 上直接取代目前的程序，主機停止服務時訊號會直接送到機器人
    #[cfg(unix)]
    {
        use std::os::unix::process::CommandExt;
        let err = cmd.exec();
        eprintln!("✗ 無法執行 start.sh：{err}");
        std::process::exit(1);
    }

    #[cfg(not(unix))]
    {
        match cmd.status() {
            Ok(s) => std::process::exit(s.code().unwrap_or(1)),
            Err(e) => {
                eprintln!("✗ 無法執行 start.sh：{e}");
                std::process::exit(1);
            }
        }
    }
}
