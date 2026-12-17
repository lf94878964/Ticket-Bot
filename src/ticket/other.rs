use serde_json::{json, Value};

use crate::{app::App, discord::{components::*, interaction::Interaction}, store::{Draft, Kind}};

use super::open;

pub async fn start(app: &App, it: &Interaction) -> anyhow::Result<()> {
    let d = app.store.new_draft(it.user_id, Kind::Other).await?;
    it.reply(&app.rest, json!({
        "content": app.texts.t("other.intro"),
        "components": [row(vec![app.texts.button(format!("ot_form:{}", d.id), "other.btn_fill", "other_fill", PRIMARY)])]
    })).await
}

fn form(app: &App, d: &Draft) -> Value {
    let t = &app.texts;
    modal(&format!("ot_modal:{}", d.id), &t.t("other.modal_title"), vec![
        input(Input { id: "subject", label: &t.t("other.subject"), max: 100, value: d.input("subject"), ..Default::default() }),
        input(Input { id: "detail", label: &t.t("other.detail"), paragraph: true, max: 1500, value: d.input("detail"), ..Default::default() }),
        upload("evidence", &t.t("other.evidence"), &t.t("other.evidence_desc"), false, false),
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
    let (subject, detail) = (it.text("subject"), it.text("detail"));
    d.inputs.insert("subject".into(), subject.clone());
    d.inputs.insert("detail".into(), detail.clone());
    d.ready = false;
    app.store.save_draft(d.clone()).await?;
    let retry = format!("ot_form:{}", d.id);
    if !open::save_attachments(app, &mut d, &it.files("evidence")).await? {
        return open::show_retry(app, it, &t.t("common.too_large"), retry).await;
    }
    d.fields = vec![("主旨".into(), subject), ("詳細說明".into(), detail)];
    d.ready = true;
    app.store.save_draft(d.clone()).await?;
    open::show_confirm(app, it, &d, "other.confirm", retry, "").await
}
