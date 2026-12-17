use serde::{Deserialize, Serialize};

use crate::{config::Config, store::StaffFile};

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

pub fn level_of(cfg: &Config, staff: &StaffFile, user: u64, roles: &[u64]) -> Level {
    if cfg.staff.super_admins.contains(&user) {
        return Level::Super;
    }
    if cfg.staff.admins.contains(&user)
        || staff.admins.contains(&user)
        || roles.iter().any(|r| cfg.roles.admin.contains(r))
    {
        return Level::Admin;
    }
    if cfg.staff.supports.contains(&user)
        || staff.supports.contains(&user)
        || roles.contains(&cfg.roles.support)
    {
        return Level::Support;
    }
    Level::None
}
