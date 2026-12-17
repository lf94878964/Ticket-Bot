use serde_json::{json, Value};

use crate::{app::App, discord::{components::*, interaction::Interaction, rest::is_not_found}, store::{Draft, Kind}};

use super::open;

/// 只接受 Discord 官方邀請網域，回傳邀請碼。
pub fn invite_code(link: &str) -> Option<&str> {
    let s = link.trim();
    let s = s.strip_prefix("https://").unwrap_or(s);
    let s = s.strip_prefix("www.").unwrap_or(s);
    let code = ["discord.gg/", "discord.com/invite/", "discordapp.com/invite/"]
        .iter()
        .find_map(|p| s.strip_prefix(p))?;
    let code = code.strip_suffix('/').unwrap_or(code);
    (!code.is_empty() && code.chars().all(|c| c.is_ascii_alphanumeric() || c == '-')).then_some(code)
}

pub async fn start(app: &App, it: &Interaction) -> anyhow::Result<()> {
    let d = app.store.new_draft(it.user_id, Kind::Partnership).await?;
    it.reply(&app.rest, json!({
        "content": app.texts.t("partner.intro"),
        "components": [row(vec![app.texts.button(format!("pt_form:{}", d.id), "partner.btn_fill", "partner_fill", PRIMARY)])]
    })).await
}

fn form(app: &App, d: &Draft) -> Value {
    let t = &app.texts;
    modal(&format!("pt_modal:{}", d.id), &t.t("partner.modal_title"), vec![
        input(Input { id: "invite", label: &t.t("partner.invite"), max: 50, value: d.input("invite"), ..Default::default() }),
        input(Input { id: "promo", label: &t.t("partner.promo"), paragraph: true, max: 1500, value: d.input("promo"), ..Default::default() }),
        agreements(&t.t("common.agree_label"), &[t.t("partner.agree_rules"), t.t("partner.agree_rep")]),
    ])
}

pub async fn open_modal(app: &App, it: &Interaction, draft_id: &str) -> anyhow::Result<()> {
    match app.store.draft(draft_id, it.user_id).await {
        Some(d) => it.modal(&app.rest, form(app, &d)).await,
        None => it.say(&app.rest, &app.texts.t("common.expired")).await,
    }
}

pub async fn submitted(app: &App, it: &Interaction, draft_id: &str) -> anyhow::Result<()> {
    it.defer(&app.rest).await?;
    let t = &app.texts;
    let Some(mut d) = app.store.draft(draft_id, it.user_id).await else {
        return it.edit(&app.rest, json!({"content": t.t("common.expired")})).await;
    };
    let (link, promo) = (it.text("invite"), it.text("promo"));
    d.inputs.insert("invite".into(), link.clone());
    d.inputs.insert("promo".into(), promo.clone());
    d.ready = false;
    app.store.save_draft(d.clone()).await?;
    let retry = format!("pt_form:{}", d.id);

    let Some(code) = invite_code(&link) else {
        return open::show_retry(app, it, &t.t("partner.bad_link"), retry).await;
    };
    let invite = match app.rest.get(&format!("/invites/{code}?with_counts=true")).await {
        Ok(v) if v["guild"]["id"].is_string() => v,
        Ok(_) => return open::show_retry(app, it, &t.t("partner.invalid_invite"), retry).await,
        Err(e) if is_not_found(&e) => return open::show_retry(app, it, &t.t("partner.invalid_invite"), retry).await,
        Err(e) => return Err(e),
    };
    if let Some(expires) = invite["expires_at"].as_str() {
        let msg = t.f("partner.not_permanent", &[("expires", expires)]);
        return open::show_retry(app, it, &msg, retry).await;
    }
    let guild = &invite["guild"];
    let members = invite["approximate_member_count"].as_u64().map_or("未知".into(), |n| format!("約 {n} 人"));
    d.fields = vec![
        ("伺服器名稱".into(), guild["name"].as_str().unwrap_or("?").to_string()),
        ("伺服器 ID".into(), guild["id"].as_str().unwrap_or("?").to_string()),
        ("伺服器人數".into(), members),
        ("邀請期限".into(), "永久".into()),
        ("邀請連結".into(), format!("https://discord.gg/{code}")),
        ("合作宣傳文".into(), promo),
        ("同意事項".into(), format!("{}\n{}", t.t("partner.agree_rules"), t.t("partner.agree_rep"))),
    ];
    d.ready = true;
    app.store.save_draft(d.clone()).await?;
    open::show_confirm(app, it, &d, "partner.confirm", retry, "").await
}

#[cfg(test)]
mod tests {
    use super::invite_code;

    #[test]
    fn only_official_domains() {
        assert_eq!(invite_code("https://discord.gg/abc-1"), Some("abc-1"));
        assert_eq!(invite_code("discord.com/invite/XyZ/"), Some("XyZ"));
        for bad in ["https://evil.com/discord.gg/a", "https://discord.gg.evil.com/a", "https://discord.gg/", "discord.gg/a?x=1", "discord.gg/../users"] {
            assert_eq!(invite_code(bad), None, "{bad}");
        }
    }
}
