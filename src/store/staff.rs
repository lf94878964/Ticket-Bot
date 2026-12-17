//! 指令新增的人員與客服停權名單：data/staff.json
use std::{collections::BTreeMap, path::Path};

use serde::{Deserialize, Serialize};

use super::Store;
use crate::util;

#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct Suspension { pub reason: String, pub by: u64, pub at: i64 }

#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct StaffFile {
    #[serde(default)] pub admins: Vec<u64>,
    #[serde(default)] pub supports: Vec<u64>,
    #[serde(default)] pub suspended: BTreeMap<u64, Suspension>,
    #[serde(default)] pub panel_message_id: Option<u64>,
}

pub(super) fn load(root: &Path) -> anyhow::Result<StaffFile> {
    match std::fs::read(root.join("staff.json")) {
        Ok(b) => Ok(serde_json::from_slice(&b)?),
        Err(_) => Ok(StaffFile::default()),
    }
}

impl Store {
    pub async fn staff(&self) -> StaffFile {
        self.lock().await.staff.clone()
    }

    pub async fn update_staff(&self, f: impl FnOnce(&mut StaffFile)) -> anyhow::Result<()> {
        let mut inner = self.lock().await;
        let mut next = inner.staff.clone();
        f(&mut next);
        util::write_json(&self.root.join("staff.json"), &next)?;
        inner.staff = next;
        Ok(())
    }

    pub async fn suspend(&self, user: u64, by: u64, reason: &str) -> anyhow::Result<()> {
        let s = Suspension { reason: reason.to_string(), by, at: util::now() };
        self.update_staff(|f| { f.suspended.insert(user, s); }).await
    }
}
