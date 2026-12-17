//! 停權清單查詢與申訴資格判定。
use anyhow::{Context, Result};
use chrono::{DateTime, NaiveDateTime, TimeZone};
use serde_json::Value;

use crate::{config::AppealCfg, util};

#[derive(Debug, Clone, PartialEq)]
pub struct Ban {
    pub reason: String,
    pub punished_at: i64,
}

#[derive(Debug, Clone, PartialEq)]
pub enum Eligibility {
    NoRecord,
    Blocked(Ban, i64),
    Expired(Ban, i64),
    Eligible(Ban, i64),
}

fn id_of(v: &Value) -> Option<u64> {
    v.as_u64().or_else(|| v.as_str()?.trim().parse().ok())
}

/// 接受秒、毫秒、數字字串、RFC3339 或 "YYYY-MM-DD HH:MM:SS" (視為 UTC+8)。
fn time_of(v: &Value) -> Option<i64> {
    let num = v.as_f64().or_else(|| v.as_str()?.trim().parse().ok());
    if let Some(n) = num {
        return Some(if n > 1e11 { (n / 1000.0) as i64 } else { n as i64 });
    }
    let s = v.as_str()?.trim();
    if let Ok(t) = DateTime::parse_from_rfc3339(s) {
        return Some(t.timestamp());
    }
    let naive = ["%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S%.f"]
        .iter()
        .find_map(|f| NaiveDateTime::parse_from_str(s, f).ok())?;
    Some(util::taipei().from_local_datetime(&naive).single()?.timestamp())
}

/// `bans` 可以是陣列，也可以是以 user_id 為 key 的物件。多筆取最新一筆。
pub fn find_ban(doc: &Value, user: u64) -> Result<Option<Ban>> {
    let bans = doc.get("bans").context("回應缺少 bans 欄位")?;
    let records: Vec<&Value> = match bans {
        Value::Array(a) => a.iter().filter(|r| r.get("user_id").and_then(id_of) == Some(user)).collect(),
        Value::Object(m) => m
            .iter()
            .filter(|(k, r)| r.get("user_id").and_then(id_of).or_else(|| k.parse().ok()) == Some(user))
            .map(|(_, r)| r)
            .collect(),
        _ => anyhow::bail!("bans 格式無法辨識"),
    };
    let mut parsed = Vec::new();
    for r in records {
        // 查到本人紀錄但時間讀不懂時要回報錯誤，不能當成沒有紀錄
        let punished_at = r.get("punished_at").and_then(time_of).context("punished_at 格式無法辨識")?;
        let reason = r.get("reason").and_then(Value::as_str).unwrap_or("未提供").to_string();
        parsed.push(Ban { reason, punished_at });
    }
    Ok(parsed.into_iter().max_by_key(|b| b.punished_at))
}

pub fn judge(cfg: &AppealCfg, ban: Option<Ban>, now: i64) -> Eligibility {
    let Some(ban) = ban else { return Eligibility::NoRecord };
    let deadline = util::appeal_deadline(ban.punished_at, cfg.window_days);
    let compact: String = ban.reason.chars().filter(|c| !c.is_whitespace()).collect();
    if cfg.blocked_keywords.iter().any(|k| compact.contains(k.as_str())) {
        Eligibility::Blocked(ban, deadline)
    } else if now >= deadline {
        Eligibility::Expired(ban, deadline)
    } else {
        Eligibility::Eligible(ban, deadline)
    }
}

pub async fn check(http: &reqwest::Client, cfg: &AppealCfg, user: u64) -> Result<Eligibility> {
    let doc: Value = http
        .get(&cfg.ban_url)
        .timeout(std::time::Duration::from_secs(10))
        .send()
        .await?
        .error_for_status()?
        .json()
        .await?;
    Ok(judge(cfg, find_ban(&doc, user)?, util::now()))
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn cfg() -> AppealCfg {
        AppealCfg { ban_url: String::new(), window_days: 14, blocked_keywords: vec!["不可申訴".into()] }
    }

    #[test]
    fn parses_both_shapes() {
        let a = json!({"bans":[{"user_id":"5","reason":"舊","punished_at":100},{"user_id":5,"reason":"新","punished_at":"200"}]});
        assert_eq!(find_ban(&a, 5).unwrap().unwrap().reason, "新");
        let o = json!({"bans":{"7":{"reason":"x","punished_at":1750000000000u64}}});
        assert_eq!(find_ban(&o, 7).unwrap().unwrap().punished_at, 1750000000);
        assert_eq!(find_ban(&o, 8).unwrap(), None);
        assert!(find_ban(&json!({"bans":[{"user_id":5,"punished_at":"??"}]}), 5).is_err());
    }

    #[test]
    fn judges() {
        let ban = |r: &str| Some(Ban { reason: r.into(), punished_at: 0 });
        let deadline = util::appeal_deadline(0, 14);
        assert!(matches!(judge(&cfg(), ban("刷頻"), deadline - 1), Eligibility::Eligible(..)));
        assert!(matches!(judge(&cfg(), ban("刷頻"), deadline), Eligibility::Expired(..)));
        assert!(matches!(judge(&cfg(), ban("詐騙 (不可 申訴)"), 0), Eligibility::Blocked(..)));
        assert_eq!(judge(&cfg(), None, 0), Eligibility::NoRecord);
    }
}
