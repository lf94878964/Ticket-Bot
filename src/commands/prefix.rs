//! 後台前綴指令。指定頻道與其討論串、客服單討論串可省略前綴。
use serde_json::{json, Value};

use super::actions::{self, Command, Ctx};
use crate::{app::App, discord::interaction::snowflake, perm::Level};

pub const HELP: &str = "\
`panel` 重新發送開單面板
`reload` 重新載入文字檔
`claim` 認領　`info` 資訊　`send <內容>` 以客服身分發送
`add <@人>`　`remove <@人>`　`transfer <@客服>`
`close [原因]` 關單
`history <@人>`　`suspend <@人> [原因]`　`unsuspend <@人>`
`staff add <@人> <admin|support>`　`staff remove <@人>`　`staff list`";

fn user_arg(s: &str) -> Option<u64> {
    s.trim_start_matches("<@").trim_start_matches('!').trim_end_matches('>').parse().ok().filter(|&n| n > 10_000)
}

/// None = 不是指令；Some(None) = 是指令但參數錯誤或 help
pub fn parse(input: &str) -> Option<Option<Command>> {
    let input = input.trim();
    let (name, rest) = input.split_once(char::is_whitespace).unwrap_or((input, ""));
    let rest = rest.trim();
    let mut words = rest.split_whitespace();
    let first = words.next().unwrap_or_default();
    let tail = rest[first.len()..].trim().to_string();
    Some(match name {
        "help" => None,
        "panel" => Some(Command::Panel),
        "reload" => Some(Command::Reload),
        "claim" => Some(Command::Claim),
        "info" => Some(Command::Info),
        "send" => Some(Command::Send(rest.to_string())),
        "add" => user_arg(first).map(Command::Add),
        "remove" => user_arg(first).map(Command::Remove),
        "transfer" => user_arg(first).map(Command::Transfer),
        "close" => Some(Command::Close((!rest.is_empty()).then(|| rest.to_string()))),
        "history" => user_arg(first).map(Command::History),
        "suspend" => user_arg(first).map(|u| Command::Suspend(u, tail)),
        "unsuspend" => user_arg(first).map(Command::Unsuspend),
        "staff" => match first {
            "list" => Some(Command::StaffList),
            "remove" => user_arg(&tail).map(Command::StaffRemove),
            "add" => {
                let mut a = tail.split_whitespace();
                let user = a.next().and_then(user_arg);
                let level = match a.next() { Some("admin") => Some(Level::Admin), Some("support") => Some(Level::Support), _ => None };
                user.zip(level).map(|(u, l)| Command::StaffAdd(u, l))
            }
            _ => None,
        },
        _ => return None,
    })
}

pub async fn handle(app: &App, d: &Value) -> anyhow::Result<()> {
    if d["author"]["bot"].as_bool() == Some(true) || d["guild_id"].is_null() {
        return Ok(());
    }
    let (Some(channel), Some(user), Some(message)) = (snowflake(&d["channel_id"]), snowflake(&d["author"]["id"]), snowflake(&d["id"])) else {
        return Ok(());
    };
    let content = d["content"].as_str().unwrap_or_default();
    let roles: Vec<u64> = d["member"]["roles"].as_array().into_iter().flatten().filter_map(snowflake).collect();

    let prefixed = content.strip_prefix(&app.cfg.commands.prefix);
    let body = match prefixed {
        Some(rest) => rest,
        None => {
            if !no_prefix_allowed(app, channel).await { return Ok(()); }
            content
        }
    };
    let Some(parsed) = parse(body) else { return Ok(()) };
    if app.level(user, &roles).await < app.perms.get().prefix_min_level {
        // 無前綴時一般聊天剛好符合指令字，保持沉默
        if prefixed.is_none() { return Ok(()); }
        return reply(app, channel, message, &app.texts.t("common.no_permission")).await;
    }
    let mut close_after = None;
    let answer = match parsed {
        None => HELP.to_string(),
        Some(cmd) => {
            let ctx = Ctx { user, roles, channel };
            close_after = actions::pending_close(app, &ctx, &cmd).await;
            actions::run(app, &ctx, cmd).await.unwrap_or_else(|e| {
                tracing::error!("指令失敗: {e:#}");
                app.texts.t("common.error")
            })
        }
    };
    reply(app, channel, message, &answer).await.ok();
    if let Some((id, reason)) = close_after {
        crate::ticket::close::close(app, &id, user, Some(reason)).await?;
    }
    Ok(())
}

async fn no_prefix_allowed(app: &App, channel: u64) -> bool {
    let list = &app.cfg.channels.no_prefix;
    if list.contains(&channel) || app.store.by_thread(channel).await.is_some() {
        return true;
    }
    match app.rest.get(&format!("/channels/{channel}")).await {
        Ok(c) => snowflake(&c["parent_id"]).is_some_and(|p| list.contains(&p) && matches!(c["type"].as_u64(), Some(10..=12))),
        Err(_) => false,
    }
}

async fn reply(app: &App, channel: u64, message: u64, text: &str) -> anyhow::Result<()> {
    app.rest.send_message(channel, json!({
        "content": crate::util::truncate(text, 2000),
        "message_reference": {"message_id": message.to_string(), "fail_if_not_exists": false},
    }), &[]).await.map(drop)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses() {
        assert!(parse("大家好").is_none());
        assert!(matches!(parse("add <@123456789>"), Some(Some(Command::Add(123456789)))));
        assert!(matches!(parse("suspend <@!123456789> 亂開 單"), Some(Some(Command::Suspend(_, r))) if r == "亂開 單"));
        assert!(matches!(parse("staff add 123456789 admin"), Some(Some(Command::StaffAdd(_, Level::Admin)))));
        assert!(matches!(parse("staff add 123456789 super"), Some(None)));
        assert!(matches!(parse("close"), Some(Some(Command::Close(None)))));
    }
}
