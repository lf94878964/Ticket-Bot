use serde_json::{json, Value};

use crate::{app::App, discord::{components::*, interaction::Interaction}, store::{Draft, Kind}};

use super::open;

fn select_message(app: &App) -> Value {
    let t = &app.texts;
    let options: Vec<Value> = t.list("comp.types").iter().enumerate()
        .map(|(i, s)| json!({"label": s, "value": i.to_string()}))
        .collect();
    json!({
        "content": t.t("comp.intro"),
        "components": [{"type": 1, "components": [{"type": 3, "custom_id": "comp_type",
            "placeholder": t.t("comp.select"), "options": options}]}]
    })
}

pub async fn start(app: &App, it: &Interaction) -> anyhow::Result<()> {
    it.reply(&app.rest, select_message(app)).await
}

fn form(app: &App, d: &Draft) -> Value {
    let t = &app.texts;
    modal(&format!("comp_modal:{}", d.id), &t.t("comp.modal_title"), vec![
        input(Input { id: "target", label: &t.t("comp.target"), max: 100, value: d.input("target"), ..Default::default() }),
        input(Input { id: "period", label: &t.t("comp.period"), required: false, max: 100, value: d.input("period"), ..Default::default() }),
        input(Input { id: "amount", label: &t.t("comp.amount"), required: false, max: 12, value: d.input("amount"), ..Default::default() }),
        upload("evidence", &t.t("comp.evidence"), &t.t("comp.evidence_desc"), true, true),
        agreements(&t.t("common.agree_label"), &[t.t("comp.agree")]),
    ])
}

/// 下拉選單選完直接開 modal (modal 最多 5 個欄位，種類只能放在這一步)
pub async fn type_selected(app: &App, it: &Interaction) -> anyhow::Result<()> {
    let index: usize = it.data["values"][0].as_str().and_then(|s| s.parse().ok()).unwrap_or(usize::MAX);
    let Some(kind_name) = app.texts.list("comp.types").get(index).cloned() else {
        return it.say(&app.rest, &app.texts.t("common.expired")).await;
    };
    let mut d = app.store.new_draft(it.user_id, Kind::Compensation).await?;
    d.inputs.insert("type".into(), kind_name);
    if let Some(currency) = ["yuzu", "silly"].get(index) {
        d.inputs.insert("currency".into(), currency.to_string());
    }
    app.store.save_draft(d.clone()).await?;
    it.modal(&app.rest, form(app, &d)).await
}

pub async fn edit(app: &App, it: &Interaction, draft_id: &str) -> anyhow::Result<()> {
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
    let (target, period, amount) = (it.text("target"), it.text("period"), it.text("amount"));
    for (k, v) in [("target", &target), ("period", &period), ("amount", &amount)] {
        d.inputs.insert(k.into(), v.clone());
    }
    d.ready = false;
    app.store.save_draft(d.clone()).await?;
    let retry = format!("comp_edit:{}", d.id);

    if amount.len() > 12 || !amount.chars().all(|c| c.is_ascii_digit()) {
        return open::show_retry(app, it, &t.t("common.bad_amount"), retry).await;
    }
    let files = it.files("evidence");
    let all_images = files.iter().all(|f| f["content_type"].as_str().is_some_and(|c| c.starts_with("image/")));
    if files.is_empty() || !all_images {
        return open::show_retry(app, it, &t.t("common.need_file"), retry).await;
    }
    if !open::save_attachments(app, &mut d, &files).await? {
        return open::show_retry(app, it, &t.t("common.too_large"), retry).await;
    }
    d.fields = vec![
        ("申請補償對象".into(), target),
        ("申請補償種類".into(), d.input("type").unwrap_or_default().to_string()),
    ];
    if !period.is_empty() {
        d.fields.push(("發生時間段".into(), period));
    }
    if !amount.is_empty() {
        d.fields.push(("柚子幣金額".into(), amount));
    }
    d.fields.push(("同意事項".into(), t.t("comp.agree")));
    d.ready = true;
    app.store.save_draft(d.clone()).await?;
    open::show_confirm(app, it, &d, "comp.confirm", retry, "").await
}
