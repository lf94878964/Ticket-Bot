//! /客服 與 /客服管理
use serde_json::{json, Value};

use super::actions::{self, Command, Ctx};
use crate::{app::App, discord::interaction::{snowflake, Interaction}, perm::Level};

fn sub(name: &str, desc: &str, options: Vec<Value>) -> Value {
    json!({"type": 1, "name": name, "description": desc, "options": options})
}

fn opt(kind: u8, name: &str, desc: &str, required: bool) -> Value {
    json!({"type": kind, "name": name, "description": desc, "required": required})
}

const STRING: u8 = 3;
const USER: u8 = 6;

pub fn definitions() -> Value {
    let mut level = opt(STRING, "級別", "權限級別", true);
    level["choices"] = json!([{"name": "管理員", "value": "admin"}, {"name": "客服", "value": "support"}]);
    json!([
        {"name": "客服", "description": "客服單操作", "contexts": [0], "options": [
            sub("認領", "接手目前的客服單", vec![]),
            sub("資訊", "查看目前客服單", vec![]),
            sub("發送", "以客服身分發送訊息", vec![opt(STRING, "內容", "訊息內容", true)]),
            sub("加入", "將成員加入客服單", vec![opt(USER, "成員", "對象", true)]),
            sub("移除", "將成員移出客服單", vec![opt(USER, "成員", "對象", true)]),
            sub("交接", "交接給另一位客服", vec![opt(USER, "客服", "接手人員", true)]),
            sub("關閉", "關閉客服單", vec![opt(STRING, "原因", "關單原因", false)]),
        ]},
        {"name": "客服管理", "description": "客服系統後台", "contexts": [0], "options": [
            sub("面板", "重新發送開單面板", vec![]),
            sub("紀錄", "查詢成員的客服單", vec![opt(USER, "成員", "對象", true)]),
            sub("停權", "禁止成員使用客服單", vec![opt(USER, "成員", "對象", true), opt(STRING, "原因", "原因", false)]),
            sub("解除停權", "解除客服停權", vec![opt(USER, "成員", "對象", true)]),
            sub("人員新增", "新增管理員或客服", vec![opt(USER, "成員", "對象", true), level]),
            sub("人員移除", "移除管理員或客服", vec![opt(USER, "成員", "對象", true)]),
            sub("人員列表", "列出人員", vec![]),
            sub("重載", "重新載入文字檔", vec![]),
        ]},
    ])
}

/// 只註冊到面板所在伺服器 (即時生效)。注意：會覆蓋此應用程式在該伺服器的指令。
pub async fn register(app: &App) -> anyhow::Result<()> {
    let (Some(&id), Some(&guild)) = (app.app_id.get(), app.guild_id.get()) else { return Ok(()) };
    app.rest.set_guild_commands(id, guild, definitions()).await
}

fn parse(data: &Value) -> Option<Command> {
    let sub = &data["options"][0];
    let value = |name: &str| sub["options"].as_array()?.iter().find(|o| o["name"] == name).map(|o| o["value"].clone());
    let user = |name: &str| value(name).as_ref().and_then(snowflake);
    let text = |name: &str| value(name).and_then(|v| v.as_str().map(String::from));
    Some(match (data["name"].as_str()?, sub["name"].as_str()?) {
        ("客服", "認領") => Command::Claim,
        ("客服", "資訊") => Command::Info,
        ("客服", "發送") => Command::Send(text("內容")?),
        ("客服", "加入") => Command::Add(user("成員")?),
        ("客服", "移除") => Command::Remove(user("成員")?),
        ("客服", "交接") => Command::Transfer(user("客服")?),
        ("客服", "關閉") => Command::Close(text("原因")),
        ("客服管理", "面板") => Command::Panel,
        ("客服管理", "紀錄") => Command::History(user("成員")?),
        ("客服管理", "停權") => Command::Suspend(user("成員")?, text("原因").unwrap_or_default()),
        ("客服管理", "解除停權") => Command::Unsuspend(user("成員")?),
        ("客服管理", "人員新增") => Command::StaffAdd(user("成員")?, if text("級別")? == "admin" { Level::Admin } else { Level::Support }),
        ("客服管理", "人員移除") => Command::StaffRemove(user("成員")?),
        ("客服管理", "人員列表") => Command::StaffList,
        ("客服管理", "重載") => Command::Reload,
        _ => return None,
    })
}

pub async fn handle(app: &App, it: &Interaction) -> anyhow::Result<()> {
    let Some(cmd) = parse(&it.data) else { return Ok(()) };
    it.defer(&app.rest).await?;
    let ctx = Ctx { user: it.user_id, roles: it.roles.clone(), channel: it.channel_id };
    let close_after = actions::pending_close(app, &ctx, &cmd).await;
    let answer = actions::run(app, &ctx, cmd).await?;
    it.edit(&app.rest, json!({"content": crate::util::truncate(&answer, 2000)})).await?;
    if let Some((id, reason)) = close_after {
        crate::ticket::close::close(app, &id, ctx.user, Some(reason)).await?;
    }
    Ok(())
}
