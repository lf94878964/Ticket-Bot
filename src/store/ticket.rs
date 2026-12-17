use std::{collections::HashMap, path::{Path, PathBuf}};

use anyhow::{Context, Result};
use serde::{Deserialize, Serialize};

use super::Store;
use crate::util;

#[derive(Debug, Clone, Copy, PartialEq, Serialize, Deserialize)]
pub enum Kind { Appeal, SpecialAppeal, Compensation, Partnership, Other }

impl Kind {
    pub fn label(self) -> &'static str {
        match self {
            Kind::Appeal => "違規申訴",
            Kind::SpecialAppeal => "特殊事由申訴",
            Kind::Compensation => "申請補償",
            Kind::Partnership => "合作申請",
            Kind::Other => "其他案件",
        }
    }
    /// 同類型上限計算時，兩種申訴視為同一類
    pub fn group(self) -> Kind {
        if self == Kind::SpecialAppeal { Kind::Appeal } else { self }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Serialize, Deserialize)]
pub enum Status { Open, Closing, Closed }

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Attachment { pub filename: String, pub size: u64 }

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct LogEntry { pub at: i64, pub actor: u64, pub action: String }

#[derive(Debug, Clone, Copy, PartialEq, Serialize, Deserialize)]
pub enum CompStatus { Pending, Done, Failed }

/// 補償批准流程
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Compensation {
    pub status: CompStatus,
    pub amount: u64,
    pub approved_by: u64,
    pub sent_at: i64,
    #[serde(default)] pub code: Option<u64>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Ticket {
    pub id: String,
    pub kind: Kind,
    pub status: Status,
    pub guild_id: u64,
    pub opener_id: u64,
    pub opener_name: String,
    pub thread_id: u64,
    pub created_at: i64,
    pub fields: Vec<(String, String)>,
    pub attachments: Vec<Attachment>,
    #[serde(default)] pub participants: Vec<u64>,
    #[serde(default)] pub assignee: Option<u64>,
    #[serde(default)] pub closed_by: Option<u64>,
    #[serde(default)] pub closed_at: Option<i64>,
    #[serde(default)] pub close_reason: Option<String>,
    #[serde(default)] pub rating: Option<u8>,
    #[serde(default)] pub survey: Option<String>,
    #[serde(default)] pub log_message_id: Option<u64>,
    #[serde(default)] pub log_thread_id: Option<u64>,
    #[serde(default)] pub dm_failed: bool,
    #[serde(default)] pub left_notified: bool,
    #[serde(default)] pub history: Vec<LogEntry>,
    /// "yuzu" / "silly"；其他類型為 None
    #[serde(default)] pub currency: Option<String>,
    #[serde(default)] pub requested_amount: Option<u64>,
    #[serde(default)] pub compensation: Option<Compensation>,
    /// 「還有其他問題嗎」的自動關單期限
    #[serde(default)] pub followup_deadline: Option<i64>,
}

impl Ticket {
    pub fn log(&mut self, actor: u64, action: impl Into<String>) {
        self.history.push(LogEntry { at: util::now(), actor, action: action.into() });
    }
}

pub(super) fn load_all(root: &Path) -> Result<HashMap<String, Ticket>> {
    let mut out = HashMap::new();
    for entry in std::fs::read_dir(root.join("ticket"))? {
        let path = entry?.path().join("ticket.json");
        if !path.is_file() {
            continue;
        }
        let mut t: Ticket = serde_json::from_slice(&std::fs::read(&path)?)
            .with_context(|| format!("損毀的紀錄: {}", path.display()))?;
        if t.status == Status::Closing {
            t.status = Status::Open; // 上次關單到一半就中斷
        }
        out.insert(t.id.clone(), t);
    }
    Ok(out)
}

impl Store {
    pub fn ticket_dir(&self, id: &str) -> PathBuf {
        self.root.join("ticket").join(id)
    }

    pub async fn reserve_ticket_id(&self) -> String {
        let mut inner = self.lock().await;
        let id = format!("T{:06}", inner.next_ticket);
        inner.next_ticket += 1;
        id
    }

    pub async fn insert_ticket(&self, t: Ticket) -> Result<()> {
        let mut inner = self.lock().await;
        util::write_json(&self.ticket_dir(&t.id).join("ticket.json"), &t)?;
        inner.tickets.insert(t.id.clone(), t);
        Ok(())
    }

    pub async fn ticket(&self, id: &str) -> Option<Ticket> {
        self.lock().await.tickets.get(id).cloned()
    }

    /// 在鎖內修改並落盤。closure 回傳 false 代表條件不符、不做任何變更。
    pub async fn update_ticket(&self, id: &str, f: impl FnOnce(&mut Ticket) -> bool) -> Result<Option<Ticket>> {
        let mut inner = self.lock().await;
        let Some(current) = inner.tickets.get(id) else { return Ok(None) };
        let mut next = current.clone();
        if !f(&mut next) {
            return Ok(None);
        }
        util::write_json(&self.ticket_dir(id).join("ticket.json"), &next)?;
        inner.tickets.insert(id.to_string(), next.clone());
        Ok(Some(next))
    }

    pub async fn find_tickets(&self, pred: impl Fn(&Ticket) -> bool) -> Vec<Ticket> {
        let mut v: Vec<Ticket> = self.lock().await.tickets.values().filter(|t| pred(t)).cloned().collect();
        v.sort_by(|a, b| a.id.cmp(&b.id));
        v
    }

    pub async fn by_thread(&self, thread: u64) -> Option<Ticket> {
        self.find_tickets(|t| t.thread_id == thread).await.pop()
    }

    pub async fn thread_deleted(&self, thread: u64) -> Result<()> {
        if let Some(t) = self.by_thread(thread).await {
            self.update_ticket(&t.id, |t| {
                if t.status != Status::Open { return false; }
                t.status = Status::Closed;
                t.closed_at = Some(util::now());
                t.close_reason = Some("討論串被手動刪除".into());
                true
            }).await?;
        }
        Ok(())
    }
}
