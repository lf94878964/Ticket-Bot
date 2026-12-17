//! 元件 JSON 建構函式。
use serde_json::{json, Value};

pub const PRIMARY: u8 = 1;
pub const SECONDARY: u8 = 2;
pub const SUCCESS: u8 = 3;
pub const DANGER: u8 = 4;

pub fn button(id: impl Into<String>, label: &str, style: u8) -> Value {
    json!({"type": 2, "custom_id": id.into(), "label": label, "style": style})
}

pub fn link_button(url: &str, label: &str) -> Value {
    json!({"type": 2, "style": 5, "url": url, "label": label})
}

pub fn row(items: Vec<Value>) -> Value {
    json!({"type": 1, "components": items})
}

fn label(text: &str, description: Option<&str>, child: Value) -> Value {
    let mut v = json!({"type": 18, "label": crate::util::truncate(text, 45), "component": child});
    if let Some(d) = description {
        v["description"] = json!(crate::util::truncate(d, 100));
    }
    v
}

pub struct Input<'a> {
    pub id: &'a str,
    pub label: &'a str,
    pub description: Option<&'a str>,
    pub paragraph: bool,
    pub required: bool,
    pub min: u32,
    pub max: u32,
    pub value: Option<&'a str>,
}

impl Default for Input<'_> {
    fn default() -> Self {
        Self { id: "", label: "", description: None, paragraph: false, required: true, min: 0, max: 100, value: None }
    }
}

pub fn input(i: Input) -> Value {
    let mut v = json!({"type": 4, "custom_id": i.id, "style": if i.paragraph { 2 } else { 1 },
        "required": i.required, "max_length": i.max});
    if i.min > 0 {
        v["min_length"] = json!(i.min);
    }
    if let Some(value) = i.value.filter(|s| !s.is_empty()) {
        v["value"] = json!(value);
    }
    label(i.label, i.description, v)
}

pub fn upload(id: &str, text: &str, description: &str, required: bool, images_only: bool) -> Value {
    let mut v = json!({"type": 19, "custom_id": id, "required": required,
        "min_values": if required { 1 } else { 0 }, "max_values": 10});
    if images_only {
        v["file_types"] = json!(["image"]);
    }
    label(text, Some(description), v)
}

/// 單一 checkbox 無法設為必填，改用 checkbox group 並要求全部勾選。
pub fn agreements(text: &str, items: &[String]) -> Value {
    let options: Vec<Value> = items
        .iter()
        .enumerate()
        .map(|(i, s)| json!({"value": i.to_string(), "label": crate::util::truncate(s, 100)}))
        .collect();
    label(text, None, json!({"type": 22, "custom_id": "agree", "required": true,
        "min_values": items.len(), "max_values": items.len(), "options": options}))
}

pub fn text_display(content: &str) -> Value {
    json!({"type": 10, "content": content})
}

pub fn modal(id: &str, title: &str, components: Vec<Value>) -> Value {
    debug_assert!(components.len() <= 5);
    json!({"custom_id": id, "title": crate::util::truncate(title, 45), "components": components})
}
