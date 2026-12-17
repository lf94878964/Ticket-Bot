//! 尚未「確認開單」的申請內容。
use std::{collections::HashMap, path::{Path, PathBuf}};

use serde::{Deserialize, Serialize};

use super::{Kind, Store};
use crate::{store::ticket::Attachment, util};

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Draft {
    pub id: String,
    pub user_id: u64,
    pub kind: Kind,
    pub created_at: i64,
    /// 填寫完成才可確認開單
    pub ready: bool,
    #[serde(default)] pub fields: Vec<(String, String)>,
    #[serde(default)] pub attachments: Vec<Attachment>,
    /// 重新填寫時帶回的原始輸入
    #[serde(default)] pub inputs: HashMap<String, String>,
    /// 一般申訴的期限
    #[serde(default)] pub deadline: Option<i64>,
}

impl Draft {
    pub fn input(&self, key: &str) -> Option<&str> {
        self.inputs.get(key).map(String::as_str)
    }
}

pub(super) fn load_all(root: &Path) -> HashMap<String, Draft> {
    let Ok(dir) = std::fs::read_dir(root.join("ticket/drafts")) else { return HashMap::new() };
    dir.flatten()
        .filter_map(|e| std::fs::read(e.path().join("draft.json")).ok())
        .filter_map(|b| serde_json::from_slice::<Draft>(&b).ok())
        .map(|d| (d.id.clone(), d))
        .collect()
}

impl Store {
    pub fn draft_dir(&self, id: &str) -> PathBuf {
        self.root.join("ticket/drafts").join(id)
    }

    pub async fn new_draft(&self, user: u64, kind: Kind) -> anyhow::Result<Draft> {
        let id = {
            let mut inner = self.lock().await;
            inner.next_draft += 1;
            format!("d{}-{}", util::now(), inner.next_draft)
        };
        let draft = Draft { id, user_id: user, kind, created_at: util::now(), ready: false,
            fields: vec![], attachments: vec![], inputs: HashMap::new(), deadline: None };
        self.save_draft(draft.clone()).await?;
        Ok(draft)
    }

    pub async fn save_draft(&self, draft: Draft) -> anyhow::Result<()> {
        let mut inner = self.lock().await;
        util::write_json(&self.draft_dir(&draft.id).join("draft.json"), &draft)?;
        inner.drafts.insert(draft.id.clone(), draft);
        Ok(())
    }

    pub async fn draft(&self, id: &str, user: u64) -> Option<Draft> {
        self.lock().await.drafts.get(id).filter(|d| d.user_id == user).cloned()
    }

    /// 取出草稿 (避免連點開出兩張單)。失敗時用 save_draft 放回。
    pub async fn take_draft(&self, id: &str, user: u64) -> Option<Draft> {
        let mut inner = self.lock().await;
        if inner.drafts.get(id)?.user_id != user {
            return None;
        }
        inner.drafts.remove(id)
    }

    pub async fn remove_draft_files(&self, id: &str) {
        std::fs::remove_dir_all(self.draft_dir(id)).ok();
    }

    pub async fn purge_drafts(&self, max_age: i64) {
        let mut inner = self.lock().await;
        let old: Vec<String> = inner.drafts.values()
            .filter(|d| util::now() - d.created_at > max_age)
            .map(|d| d.id.clone())
            .collect();
        for id in old {
            inner.drafts.remove(&id);
            std::fs::remove_dir_all(self.draft_dir(&id)).ok();
        }
    }
}
