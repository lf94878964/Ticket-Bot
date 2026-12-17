use serde_json::{json, Value};

use crate::{app::App, banlist::{self, Ban, Eligibility}, discord::{components::*, interaction::Interaction}, store::{Draft, Kind}, util};

use super::open;

pub async fn start(app: &App, it: &Interaction) -> anyhow::Result<()> {
    it.defer(&app.rest).await?;
    it.edit(&app.rest, json!({"content": app.texts.t("common.waiting")})).await?;
    let result = match banlist::check(&app.rest.http, &app.cfg.appeal, it.user_id).await {
        Ok(r) => r,
        Err(e) => {
            tracing::warn!("停權清單查詢失敗: {e:#}");
            return it.edit(&app.rest, json!({"content": app.texts.t("appeal.fetch_failed")})).await;
        }
    };
    match result {
        Eligibility::Eligible(ban, deadline) => show_entry(app, it, Some((ban, deadline)), "appeal.eligible", false).await,
        Eligibility::Blocked(ban, deadline) => show_entry(app, it, Some((ban, deadline)), "appeal.blocked", true).await,
        Eligibility::Expired(ban, deadline) => show_entry(app, it, Some((ban, deadline)), "appeal.expired_window", true).await,
        Eligibility::NoRecord => show_entry(app, it, None, "appeal.no_record", true).await,
    }
}

async fn show_entry(app: &App, it: &Interaction, ban: Option<(Ban, i64)>, status: &str, special: bool) -> anyhow::Result<()> {
    let t = &app.texts;
    let kind = if special { Kind::SpecialAppeal } else { Kind::Appeal };
    let mut draft = app.store.new_draft(it.user_id, kind).await?;
    let mut lines = vec![t.t(status)];
    if let Some((ban, deadline)) = &ban {
        let reason = util::truncate(&ban.reason, 800);
        lines.insert(0, t.f("appeal.info", &[
            ("reason", &reason), ("at", &ban.punished_at.to_string()), ("deadline", &(deadline - 1).to_string()),
        ]));
        draft.inputs.insert("ban_reason".into(), reason);
        draft.inputs.insert("ban_at".into(), ban.punished_at.to_string());
        if !special {
            draft.deadline = Some(*deadline);
        }
    }
    app.store.save_draft(draft.clone()).await?;
    lines.push(t.f("appeal.process", &[("days", &app.cfg.appeal.window_days.to_string())]));
    let btn = if special {
        lines.push(format!("**{}**", t.t("appeal.special_warning")));
        t.button(format!("ap_form:{}", draft.id), "appeal.btn_special", "appeal_special", DANGER)
    } else {
        t.button(format!("ap_form:{}", draft.id), "appeal.btn_fill", "appeal_fill", PRIMARY)
    };
    it.edit(&app.rest, json!({"content": util::truncate(&lines.join("\n\n"), 2000), "components": [row(vec![btn])]})).await
}

fn form(app: &App, d: &Draft) -> Value {
    let t = &app.texts;
    let special = d.kind == Kind::SpecialAppeal;
    let evidence = upload("evidence", &t.t("appeal.evidence"), &t.t("appeal.evidence_desc"), false, false);
    let agree = agreements(&t.t("common.agree_label"), &[t.t("appeal.agree")]);
    let mut parts = Vec::new();
    if special {
        parts.push(text_display(&t.t("appeal.special_warning")));
        parts.push(input(Input { id: "reason", label: &t.t("appeal.special_reason"),
            description: Some(&t.t("appeal.special_reason_desc")), paragraph: true,
            min: 50, max: 300, value: d.input("reason"), ..Default::default() }));
        parts.push(evidence);
    } else {
        parts.push(input(Input { id: "reason", label: &t.t("appeal.reason"), paragraph: true,
            min: 30, max: 1000, value: d.input("reason"), ..Default::default() }));
        parts.push(evidence);
        parts.push(input(Input { id: "note", label: &t.t("appeal.note"), paragraph: true,
            required: false, max: 300, value: d.input("note"), ..Default::default() }));
    }
    parts.push(agree);
    let title = if special { "appeal.modal_special_title" } else { "appeal.modal_title" };
    modal(&format!("ap_modal:{}", d.id), &t.t(title), parts)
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
    let special = d.kind == Kind::SpecialAppeal;
    let (reason, note) = (it.text("reason"), it.text("note"));
    d.inputs.insert("reason".into(), reason.clone());
    d.inputs.insert("note".into(), note.clone());
    d.ready = false;
    app.store.save_draft(d.clone()).await?;
    let retry = format!("ap_form:{}", d.id);

    let (min, max) = if special { (50, 300) } else { (30, 1000) };
    let len = reason.chars().count();
    if len < min || len > max {
        let field = t.t(if special { "appeal.special_reason" } else { "appeal.reason" });
        let msg = t.f("common.too_short", &[("field", &field), ("min", &min.to_string()), ("max", &max.to_string()), ("len", &len.to_string())]);
        return open::show_retry(app, it, &msg, retry).await;
    }
    if !open::save_attachments(app, &mut d, &it.files("evidence")).await? {
        return open::show_retry(app, it, &t.t("common.too_large"), retry).await;
    }

    d.fields.clear();
    match (d.input("ban_reason"), d.input("ban_at")) {
        (Some(r), Some(at)) => {
            let r = r.to_string();
            let at = format!("<t:{at}:F>");
            d.fields.push(("停權原因".into(), r));
            d.fields.push(("停權時間".into(), at));
        }
        _ => d.fields.push(("停權紀錄".into(), "查無紀錄".into())),
    }
    let name = t.t(if special { "appeal.special_reason" } else { "appeal.reason" });
    d.fields.push((name, reason));
    if !note.is_empty() {
        d.fields.push(("備註".into(), note));
    }
    d.fields.push(("同意事項".into(), t.t("appeal.agree")));
    d.ready = true;
    app.store.save_draft(d.clone()).await?;
    let process = t.f("appeal.process", &[("days", &app.cfg.appeal.window_days.to_string())]);
    open::show_confirm(app, it, &d, "appeal.confirm", retry, &util::truncate(&process, 1500)).await
}
