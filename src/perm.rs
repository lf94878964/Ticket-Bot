//! 權限：permissions.json，可手動編輯後用 c>reload 套用。
use std::{collections::HashMap, path::PathBuf, sync::RwLock};

use anyhow::{ensure, Context, Result};
use serde::{Deserialize, Deserializer, Serialize};

use crate::util;

/// 由低到高，可直接用 >= 比較。
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum Level {
    None,
    Support,
    Admin,
    Super,
}

impl Level {
    pub fn label(self) -> &'static str {
        match self {
            Level::None => "一般使用者",
            Level::Support => "客服",
            Level::Admin => "管理員",
            Level::Super => "總管理員",
        }
    }
}

/// ID 可寫成數字或字串。
fn ids<'de, D: Deserializer<'de>>(d: D) -> std::result::Result<Vec<u64>, D::Error> {
    #[derive(Deserialize)]
    #[serde(untagged)]
    enum Id {
        Num(u64),
        Text(String),
    }
    Vec::<Id>::deserialize(d)?
        .into_iter()
        .map(|i| match i {
            Id::Num(n) => Ok(n),
            Id::Text(s) => s.trim().parse().map_err(serde::de::Error::custom),
        })
        .collect()
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct PermFile {
    #[serde(deserialize_with = "ids")]
    pub super_admins: Vec<u64>,
    #[serde(default, deserialize_with = "ids")]
    pub admins: Vec<u64>,
    #[serde(default, deserialize_with = "ids")]
    pub supports: Vec<u64>,
    #[serde(default, deserialize_with = "ids")]
    pub admin_roles: Vec<u64>,
    #[serde(default, deserialize_with = "ids")]
    pub support_roles: Vec<u64>,
    /// 使用前綴指令所需最低級別
    pub prefix_min_level: Level,
    /// 各動作最低級別；未列出者只有總管理員可用
    #[serde(default)]
    pub actions: HashMap<String, Level>,
}

impl PermFile {
    pub fn level_of(&self, user: u64, roles: &[u64]) -> Level {
        let has = |list: &[u64]| roles.iter().any(|r| list.contains(r));
        if self.super_admins.contains(&user) {
            Level::Super
        } else if self.admins.contains(&user) || has(&self.admin_roles) {
            Level::Admin
        } else if self.supports.contains(&user) || has(&self.support_roles) {
            Level::Support
        } else {
            Level::None
        }
    }

    pub fn required(&self, action: &str) -> Level {
        self.actions.get(action).copied().unwrap_or(Level::Super)
    }
}

pub struct Permissions {
    path: PathBuf,
    data: RwLock<PermFile>,
}

impl Permissions {
    pub fn load(path: PathBuf) -> Result<Self> {
        let data = RwLock::new(read(&path)?);
        Ok(Self { path, data })
    }

    pub fn get(&self) -> PermFile {
        self.data.read().expect("lock").clone()
    }

    /// 檔案有錯時保留目前設定。
    pub fn reload(&self) -> Result<()> {
        let next = read(&self.path)?;
        *self.data.write().expect("lock") = next;
        Ok(())
    }

    /// 指令修改：先重讀檔案再寫回，才不會蓋掉手動編輯的內容。
    pub fn update(&self, f: impl FnOnce(&mut PermFile)) -> Result<()> {
        let mut guard = self.data.write().expect("lock");
        let mut next = read(&self.path)?;
        f(&mut next);
        util::write_json(&self.path, &next)?;
        *guard = next;
        Ok(())
    }
}

fn read(path: &std::path::Path) -> Result<PermFile> {
    let raw = std::fs::read(path)
        .with_context(|| format!("讀不到 {}，請由 permissions.example.json 複製一份", path.display()))?;
    let file: PermFile = serde_json::from_slice(&raw).context("permissions.json 格式錯誤")?;
    ensure!(!file.super_admins.is_empty(), "super_admins 不可為空，否則沒有人能管理機器人");
    Ok(file)
}
