//! JSON 檔案資料庫。
//! data/ticket/<編號>/ticket.json + attachments/ + transcript.html
pub mod draft;
pub mod staff;
pub mod ticket;

use std::{collections::HashMap, path::PathBuf};

use tokio::sync::Mutex;

pub use draft::Draft;
pub use staff::{StaffFile, Suspension};
pub use ticket::{Kind, Status, Ticket};

pub struct Store {
    pub root: PathBuf,
    inner: Mutex<Inner>,
}

pub(crate) struct Inner {
    pub tickets: HashMap<String, Ticket>,
    pub drafts: HashMap<String, Draft>,
    pub staff: StaffFile,
    pub next_draft: u64,
    pub next_ticket: u64,
}

impl Store {
    pub fn open(root: PathBuf) -> anyhow::Result<Self> {
        std::fs::create_dir_all(root.join("ticket/drafts"))?;
        let tickets = ticket::load_all(&root)?;
        let next_ticket = tickets.keys().filter_map(|k| k.strip_prefix('T')?.parse::<u64>().ok()).max().unwrap_or(0) + 1;
        let inner = Inner {
            tickets,
            drafts: draft::load_all(&root),
            staff: staff::load(&root)?,
            next_draft: 0,
            next_ticket,
        };
        Ok(Self { root, inner: Mutex::new(inner) })
    }

    pub(crate) async fn lock(&self) -> tokio::sync::MutexGuard<'_, Inner> {
        self.inner.lock().await
    }
}
