//! slash 與前綴指令共用的動作。每個動作回傳要顯示給操作者的文字。
use serde_json::json;

use crate::{app::App, perm::Level, store::{Status, Ticket}, ticket};

pub struct Ctx {
    pub user: u64,
    pub roles: Vec<u64>,
    pub channel: u64,
}

pub enum Command {
    Claim,
    Info,
    Send(String),
    Add(u64),
    Remove(u64),
    Transfer(u64),
    Close(Option<String>),
    History(u64),
    Suspend(u64, String),
    Unsuspend(u64),
    Panel,
    StaffAdd(u64, Level),
    StaffRemove(u64),
    StaffList,
    Reload,
}

impl Command {
    /// 對應 config [permissions] 的 key
    pub fn permission(&self) -> &'static str {
        match self {
            Command::Claim => "claim",
            Command::Info => "info",
            Command::Send(_) => "send",
            Command::Add(_) => "add",
            Command::Remove(_) => "remove",
            Command::Transfer(_) => "transfer",
            Command::Close(_) => "close",
            Command::History(_) => "history",
            Command::Suspend(..) | Command::Unsuspend(_) => "suspend",
            Command::Panel => "panel",
            Command::StaffAdd(..) | Command::StaffRemove(_) | Command::StaffList => "staff",
            Command::Reload => "reload",
        }
    }
}

/// 「附原因關單」需先回覆操作者再執行，否則回覆會把封存的討論串重新打開。
pub async fn pending_close(app: &App, ctx: &Ctx, cmd: &Command) -> Option<(String, String)> {
    let Command::Close(Some(reason)) = cmd else { return None };
    if !app.allowed(ctx.user, &ctx.roles, "close").await {
        return None;
    }
    current(app, ctx).await.map(|t| (t.id, reason.clone()))
}

const NOT_TICKET: &str = "請在開啟中的客服單討論串內使用。";

async fn current(app: &App, ctx: &Ctx) -> Option<Ticket> {
    app.store.by_thread(ctx.channel).await.filter(|t| t.status == Status::Open)
}

async fn changed(app: &App, id: &str, actor: u64, action: String, f: impl FnOnce(&mut Ticket)) -> anyhow::Result<()> {
    app.store.update_ticket(id, |t| { f(t); t.log(actor, action); true }).await?;
    ticket::backend::sync(app, id).await.unwrap_or_else(|e| tracing::error!("後台更新失敗: {e:#}"));
    Ok(())
}

pub async fn run(app: &App, ctx: &Ctx, cmd: Command) -> anyhow::Result<String> {
    if !app.allowed(ctx.user, &ctx.roles, cmd.permission()).await {
        return Ok(app.texts.t("common.no_permission"));
    }
    let me = ctx.user;
    Ok(match cmd {
        Command::Claim => {
            let Some(t) = current(app, ctx).await else { return Ok(NOT_TICKET.into()) };
            if let Some(a) = t.assignee {
                return Ok(format!("此單已由 <@{a}> 負責，如需更換請用交接。"));
            }
            changed(app, &t.id, me, "認領".into(), |t| t.assignee = Some(me)).await?;
            app.rest.add_thread_member(t.thread_id, me).await?;
            app.rest.send_message(t.thread_id, json!({"content": format!("<@{me}> 已接手此客服單。")}), &[]).await?;
            "已認領。".into()
        }
        Command::Info => {
            let Some(t) = app.store.by_thread(ctx.channel).await else { return Ok(NOT_TICKET.into()) };
            let assignee = t.assignee.map_or("無".into(), |a| format!("<@{a}>"));
            format!("{} {}\n開單者：<@{}>\n負責客服：{assignee}\n開單時間：<t:{}:f>", t.id, t.kind.label(), t.opener_id, t.created_at)
        }
        Command::Send(text) => {
            let Some(t) = current(app, ctx).await else { return Ok(NOT_TICKET.into()) };
            if text.trim().is_empty() {
                return Ok("請輸入內容。".into());
            }
            app.rest.send_message(t.thread_id, json!({"embeds": [{"title": "客服回覆", "description": crate::util::truncate(&text, 4000), "color": 0x5865F2}]}), &[]).await?;
            app.store.update_ticket(&t.id, |t| { t.log(me, "以客服身分發送訊息"); true }).await?;
            "已發送。".into()
        }
        Command::Add(user) => {
            let Some(t) = current(app, ctx).await else { return Ok(NOT_TICKET.into()) };
            app.rest.add_thread_member(t.thread_id, user).await?;
            changed(app, &t.id, me, format!("加入 {user}"), |t| if !t.participants.contains(&user) { t.participants.push(user) }).await?;
            format!("已將 <@{user}> 加入。")
        }
        Command::Remove(user) => {
            let Some(t) = current(app, ctx).await else { return Ok(NOT_TICKET.into()) };
            if user == t.opener_id {
                return Ok("不能移除開單者，請改用關單。".into());
            }
            app.rest.remove_thread_member(t.thread_id, user).await?;
            changed(app, &t.id, me, format!("移除 {user}"), |t| t.participants.retain(|&u| u != user)).await?;
            format!("已將 <@{user}> 移除。")
        }
        Command::Transfer(user) => {
            let Some(t) = current(app, ctx).await else { return Ok(NOT_TICKET.into()) };
            let member = app.rest.get(&format!("/guilds/{}/members/{user}", t.guild_id)).await?;
            let roles: Vec<u64> = member["roles"].as_array().into_iter().flatten().filter_map(crate::discord::interaction::snowflake).collect();
            if app.level(user, &roles).await < Level::Support {
                return Ok("交接對象必須是客服以上人員。".into());
            }
            app.rest.add_thread_member(t.thread_id, user).await?;
            changed(app, &t.id, me, format!("交接給 {user}"), |t| t.assignee = Some(user)).await?;
            app.rest.send_message(t.thread_id, json!({
                "content": format!("此客服單已交接給 <@{user}>。"),
                "allowed_mentions": {"users": [user.to_string()]}
            }), &[]).await?;
            "已交接。".into()
        }
        Command::Close(reason) => {
            let Some(t) = current(app, ctx).await else { return Ok(NOT_TICKET.into()) };
            match reason {
                // 指令關單必須附原因；不附原因時走按鈕的二次確認
                None => {
                    app.rest.send_message(t.thread_id, json!({
                        "content": app.texts.t("ticket.confirm_close"),
                        "components": [{"type": 1, "components": [
                            app.texts.button(format!("close_yes:{}", t.id), "ticket.btn_confirm", "confirm", crate::discord::components::DANGER)
                        ]}]
                    }), &[]).await?;
                    "請按確認按鈕完成關單。".into()
                }
                // 實際關單由呼叫端在回覆之後執行 (見 execute_close)
                Some(_) => app.texts.t("ticket.closing"),
            }
        }
        Command::History(user) => {
            let list = app.store.find_tickets(|t| t.opener_id == user).await;
            if list.is_empty() {
                return Ok("沒有紀錄。".into());
            }
            let lines: Vec<String> = list.iter().rev().take(15).map(|t| {
                let stars = t.rating.map_or(String::new(), |r| format!(" {r}⭐"));
                format!("{} {} {:?} <#{}>{stars}", t.id, t.kind.label(), t.status, t.thread_id)
            }).collect();
            format!("<@{user}> 共 {} 張：\n{}", list.len(), lines.join("\n"))
        }
        Command::Suspend(user, reason) => {
            if app.level(user, &[]).await >= app.level(me, &ctx.roles).await {
                return Ok("不能停權同級或更高級別的人員。".into());
            }
            let reason = if reason.trim().is_empty() { "濫用客服單".to_string() } else { reason };
            app.store.suspend(user, me, &reason).await?;
            format!("已停止 <@{user}> 使用客服單。原因：{reason}")
        }
        Command::Unsuspend(user) => {
            app.store.update_staff(|s| { s.suspended.remove(&user); }).await?;
            format!("已解除 <@{user}> 的客服停權。(伺服器封鎖需另外手動解除)")
        }
        Command::Panel => {
            ticket::panel::publish(app, true).await?;
            "面板已重新發送。".into()
        }
        Command::StaffAdd(user, level) => {
            if !matches!(level, Level::Admin | Level::Support) {
                return Ok("級別只能是 admin 或 support；總管理員請改 config.toml。".into());
            }
            app.perms.update(|p| {
                p.admins.retain(|&u| u != user);
                p.supports.retain(|&u| u != user);
                if level == Level::Admin { p.admins.push(user) } else { p.supports.push(user) }
            })?;
            format!("已將 <@{user}> 設為{}。", level.label())
        }
        Command::StaffRemove(user) => {
            app.perms.update(|p| {
                p.admins.retain(|&u| u != user);
                p.supports.retain(|&u| u != user);
            })?;
            format!("已移除 <@{user}> 的個人權限。(身分組權限與總管理員不受影響)")
        }
        Command::StaffList => {
            let p = app.perms.get();
            let list = |v: &[u64], prefix: &str| if v.is_empty() { "無".into() } else { v.iter().map(|u| format!("<{prefix}{u}>")).collect::<Vec<_>>().join(" ") };
            format!("總管理員：{}\n管理員：{}　身分組：{}\n客服：{}　身分組：{}",
                list(&p.super_admins, "@"), list(&p.admins, "@"), list(&p.admin_roles, "@&"),
                list(&p.supports, "@"), list(&p.support_roles, "@&"))
        }
        Command::Reload => {
            reload(app).await
        }
    })
}

/// 三個檔案各自重載；有錯的保留舊設定並回報。
async fn reload(app: &App) -> String {
    let mut lines = Vec::new();
    match app.texts.reload() {
        Ok(()) => lines.push("✓ 文字與 emoji".to_string()),
        Err(e) => lines.push(format!("✗ 文字檔: {e:#}")),
    }
    match app.perms.reload() {
        Ok(()) => lines.push("✓ 權限".to_string()),
        Err(e) => lines.push(format!("✗ 權限: {e:#}")),
    }
    match crate::config::Config::load(&app.cfg_path) {
        Ok(c) => {
            let next = app.store.raise_ticket_start(c.tickets.start_number).await;
            lines.push(format!("✓ 起始編號 (下一張：T{next:06})"));
        }
        Err(e) => lines.push(format!("✗ config.toml: {e:#}")),
    }
    ticket::panel::publish(app, false).await.unwrap_or_else(|e| lines.push(format!("✗ 面板更新: {e:#}")));
    lines.push("config.toml 的其他項目需重新啟動才生效。".into());
    lines.join("\n")
}
