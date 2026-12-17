use std::path::Path;

use chrono::{DateTime, Duration, FixedOffset, NaiveTime, TimeZone, Utc};

pub fn now() -> i64 {
    Utc::now().timestamp()
}

pub fn taipei() -> FixedOffset {
    FixedOffset::east_opt(8 * 3600).expect("valid offset")
}

/// 申訴期限：處分日 (UTC+8) 的隔日 00:00 起算 `days` 天。回傳值為期限結束點 (不含)。
pub fn appeal_deadline(punished_at: i64, days: i64) -> i64 {
    let local: DateTime<FixedOffset> = taipei().timestamp_opt(punished_at, 0).single().unwrap_or_default();
    let start = (local.date_naive() + Duration::days(1)).and_time(NaiveTime::MIN);
    let start = taipei().from_local_datetime(&start).single().expect("固定時區");
    (start + Duration::days(days)).timestamp()
}

/// 先寫暫存檔再改名，避免中途當機留下半個 JSON。
pub fn write_json<T: serde::Serialize>(path: &Path, value: &T) -> anyhow::Result<()> {
    if let Some(parent) = path.parent() {
        std::fs::create_dir_all(parent)?;
    }
    let tmp = path.with_extension("tmp");
    std::fs::write(&tmp, serde_json::to_vec_pretty(value)?)?;
    std::fs::rename(tmp, path)?;
    Ok(())
}

/// 上傳檔名只保留安全字元，避免路徑跳脫。
pub fn safe_filename(name: &str) -> String {
    let cleaned: String = name
        .chars()
        .map(|c| if c.is_alphanumeric() || matches!(c, '.' | '-' | '_') { c } else { '_' })
        .collect();
    let chars: Vec<char> = cleaned.trim_start_matches('.').chars().collect();
    let tail: String = chars[chars.len().saturating_sub(80)..].iter().collect();
    if tail.is_empty() { "file".into() } else { tail }
}

pub fn truncate(s: &str, max: usize) -> String {
    if s.chars().count() <= max {
        s.to_string()
    } else {
        s.chars().take(max.saturating_sub(1)).chain(['…']).collect()
    }
}

pub fn html_escape(s: &str) -> String {
    s.replace('&', "&amp;").replace('<', "&lt;").replace('>', "&gt;").replace('"', "&quot;")
}

#[cfg(test)]
mod tests {
    use super::*;

    fn ts(s: &str) -> i64 {
        DateTime::parse_from_rfc3339(s).unwrap().timestamp()
    }

    #[test]
    fn deadline_starts_next_midnight_in_taipei() {
        let expected = ts("2026-06-16T00:00:00+08:00");
        assert_eq!(appeal_deadline(ts("2026-06-01T00:00:00+08:00"), 14), expected);
        assert_eq!(appeal_deadline(ts("2026-06-01T23:59:59+08:00"), 14), expected);
        // UTC 仍是 5/31，但台北已是 6/1
        assert_eq!(appeal_deadline(ts("2026-05-31T17:00:00Z"), 14), expected);
    }

    #[test]
    fn filename_cannot_escape() {
        assert_eq!(safe_filename("../../etc/passwd"), "_.._etc_passwd");
        assert_eq!(safe_filename("..."), "file");
    }
}
