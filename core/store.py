"""JSON 檔案資料庫。data/ticket/<編號>/ticket.json + attachments/ + transcript.html"""
from __future__ import annotations

import copy
import json
import logging
import shutil
from dataclasses import asdict, dataclass, field, fields as dc_fields
from pathlib import Path

from .util import now, write_json

log = logging.getLogger(__name__)

KIND_LABEL = {"appeal": "違規申訴", "special": "特殊事由申訴", "comp": "申請補償", "partner": "合作申請", "other": "其他案件"}


def kind_group(kind: str) -> str:
    return "appeal" if kind == "special" else kind


@dataclass
class Ticket:
    id: str
    kind: str
    status: str  # open / closing / closed
    guild_id: int
    opener_id: int
    opener_name: str
    thread_id: int
    created_at: int
    fields: list = field(default_factory=list)
    attachments: list = field(default_factory=list)
    participants: list = field(default_factory=list)
    assignee: int | None = None
    closed_by: int | None = None
    closed_at: int | None = None
    close_reason: str | None = None
    rating: int | None = None
    survey: str | None = None
    log_message_id: int | None = None
    log_thread_id: int | None = None
    dm_failed: bool = False
    left_notified: bool = False
    history: list = field(default_factory=list)
    currency: str | None = None  # yuzu / silly
    requested_amount: int | None = None
    compensation: dict | None = None  # status pending/done/failed, amount, approved_by, sent_at, code
    followup_deadline: int | None = None
    lang: str = "zh-TW"  # 開單者的介面語言
    first_response_at: int | None = None
    close_reason_key: str | None = None  # 系統產生的關單原因，私訊時可翻譯

    @property
    def label(self) -> str:
        return KIND_LABEL[self.kind]

    def log_action(self, actor: int, action: str) -> None:
        self.history.append({"at": now(), "actor": actor, "action": action})


@dataclass
class Draft:
    id: str
    user_id: int
    kind: str
    created_at: int = field(default_factory=now)
    ready: bool = False
    fields: list = field(default_factory=list)
    attachments: list = field(default_factory=list)  # {"filename", "size"}
    inputs: dict = field(default_factory=dict)
    deadline: int | None = None


class Store:
    def __init__(self, root: Path, start_number: int = 1):
        self.root = Path(root)
        (self.root / "ticket").mkdir(parents=True, exist_ok=True)
        shutil.rmtree(self.root / "ticket" / "drafts", ignore_errors=True)  # 草稿只存在記憶體，殘留檔案清掉
        self.tickets: dict[str, Ticket] = {}
        known = {f.name for f in dc_fields(Ticket)}
        for p in (self.root / "ticket").glob("T*/ticket.json"):
            try:
                t = Ticket(**{k: v for k, v in json.loads(p.read_text("utf-8")).items() if k in known})
            except Exception as e:  # 損毀的檔案不能讓整個機器人起不來
                raise RuntimeError(f"損毀的紀錄: {p}: {e}") from e
            if t.status == "closing":
                t.status = "open"  # 上次關單到一半就中斷
            self.tickets[t.id] = t
        nums = [int(i[1:]) for i in self.tickets if i[1:].isdigit()]
        self.next_ticket = max(max(nums, default=0) + 1, start_number)
        self.drafts: dict[str, Draft] = {}
        self._draft_seq = 0
        staff = {}
        try:
            staff = json.loads((self.root / "staff.json").read_text("utf-8"))
        except FileNotFoundError:
            pass
        self.suspended: dict[int, dict] = {int(k): v for k, v in staff.get("suspended", {}).items()}
        self.panel_message_id: int | None = staff.get("panel_message_id")
        self.last_report: str | None = staff.get("last_report")
        try:
            self.replies: dict[str, str] = json.loads((self.root / "replies.json").read_text("utf-8"))
        except FileNotFoundError:
            self.replies = {}
        self.creating: dict[tuple, int] = {}  # (使用者, 類型) → 正在建立中的單數

    # ── 工單 ─────────────────────────────────────────────
    def ticket_dir(self, tid: str) -> Path:
        return self.root / "ticket" / tid

    def reserve_id(self) -> str:
        tid = f"T{self.next_ticket:06d}"
        self.next_ticket += 1
        return tid

    def raise_start(self, n: int) -> int:
        """只會往上調，避免與既有工單撞號。"""
        self.next_ticket = max(self.next_ticket, n)
        return self.next_ticket

    def _save(self, t: Ticket) -> None:
        write_json(self.ticket_dir(t.id) / "ticket.json", asdict(t))

    def insert(self, t: Ticket) -> None:
        self._save(t)
        self.tickets[t.id] = t

    def get(self, tid: str) -> Ticket | None:
        return self.tickets.get(tid)

    def update(self, tid: str, fn) -> Ticket | None:
        """fn 回傳 False 代表條件不符、不做任何變更。事件迴圈單執行緒且此處沒有 await，所以是原子的。"""
        cur = self.tickets.get(tid)
        if cur is None:
            return None
        nxt = copy.deepcopy(cur)
        if fn(nxt) is False:
            return None
        self._save(nxt)
        self.tickets[tid] = nxt
        return nxt

    def find(self, pred) -> list[Ticket]:
        return sorted((t for t in self.tickets.values() if pred(t)), key=lambda t: t.id)

    def by_thread(self, thread_id: int) -> Ticket | None:
        return next((t for t in self.tickets.values() if t.thread_id == thread_id), None)

    # ── 草稿 ─────────────────────────────────────────────
    def draft_dir(self, did: str) -> Path:
        return self.root / "ticket" / "drafts" / did

    def new_draft(self, user: int, kind: str) -> Draft:
        self._draft_seq += 1
        d = Draft(id=f"d{now()}x{self._draft_seq}", user_id=user, kind=kind)
        self.drafts[d.id] = d
        return d

    def draft(self, did: str, user: int) -> Draft | None:
        d = self.drafts.get(did)
        return d if d and d.user_id == user else None

    def take_draft(self, did: str, user: int) -> Draft | None:
        """取出草稿 (避免連點開出兩張單)。失敗時用 put_draft 放回。"""
        return self.drafts.pop(did) if self.draft(did, user) else None

    def put_draft(self, d: Draft) -> None:
        self.drafts[d.id] = d

    def drop_draft_files(self, did: str) -> None:
        shutil.rmtree(self.draft_dir(did), ignore_errors=True)

    def purge_drafts(self, max_age: int) -> None:
        for d in [d for d in self.drafts.values() if now() - d.created_at > max_age]:
            del self.drafts[d.id]
            self.drop_draft_files(d.id)

    # ── 客服停權 / 面板 ──────────────────────────────────
    def _save_staff(self) -> None:
        write_json(self.root / "staff.json", {"suspended": {str(k): v for k, v in self.suspended.items()},
                                              "panel_message_id": self.panel_message_id, "last_report": self.last_report})

    def suspend(self, user: int, by: int, reason: str) -> None:
        self.suspended[user] = {"reason": reason, "by": by, "at": now()}
        self._save_staff()

    def unsuspend(self, user: int) -> None:
        self.suspended.pop(user, None)
        self._save_staff()

    def set_last_report(self, week: str) -> None:
        self.last_report = week
        self._save_staff()

    def save_reply(self, name: str, text: str | None) -> None:
        """text=None 代表刪除。"""
        if text is None:
            self.replies.pop(name, None)
        else:
            self.replies[name] = text
        write_json(self.root / "replies.json", self.replies)

    def set_panel_message(self, mid: int | None) -> None:
        self.panel_message_id = mid
        self._save_staff()
