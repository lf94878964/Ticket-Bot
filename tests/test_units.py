import json, sys, time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest
from core.perms import Level, Permissions
from core.store import Store, Ticket
from core.texts import Texts, parse_emoji
from core.util import appeal_deadline, safe_filename
from tickets import approve, banlist
from tickets.partnership import invite_code


def ts(s): return int(datetime.fromisoformat(s).timestamp())


def test_deadline():
    expected = ts("2026-06-16T00:00:00+08:00")
    assert appeal_deadline(ts("2026-06-01T00:00:00+08:00"), 14) == expected
    assert appeal_deadline(ts("2026-06-01T23:59:59+08:00"), 14) == expected
    assert appeal_deadline(ts("2026-05-31T17:00:00+00:00"), 14) == expected  # UTC 仍是 5/31，台北已是 6/1


def test_filename():
    assert safe_filename("../../etc/passwd") == "_.._etc_passwd"
    assert safe_filename("...") == "file"
    assert safe_filename("證據 1.png") == "證據_1.png"


def test_ban_parse_and_judge():
    a = {"bans": [{"user_id": "5", "reason": "舊", "punished_at": 100}, {"user_id": 5, "reason": "新", "punished_at": "200"}]}
    assert banlist.find_ban(a, 5).reason == "新"
    o = {"bans": {"7": {"reason": "x", "punished_at": 1750000000000}}}
    assert banlist.find_ban(o, 7).punished_at == 1750000000
    assert banlist.find_ban(o, 8) is None
    assert banlist.find_ban({"bans": [{"user_id": 1, "punished_at": "2026-06-01 10:00:00"}]}, 1).punished_at == ts("2026-06-01T10:00:00+08:00")
    with pytest.raises(ValueError):
        banlist.find_ban({"bans": [{"user_id": 5, "punished_at": "??"}]}, 5)
    deadline = appeal_deadline(0, 14)
    ban = banlist.Ban("刷頻", 0)
    kw = ["不可申訴"]
    assert banlist.judge(kw, 14, ban, deadline - 1)[0] == "eligible"
    assert banlist.judge(kw, 14, ban, deadline)[0] == "expired"
    assert banlist.judge(kw, 14, banlist.Ban("詐騙 (不可 申訴)", 0), 0)[0] == "blocked"
    assert banlist.judge(kw, 14, None, 0)[0] == "none"


def test_invite():
    assert invite_code("https://discord.gg/abc-1") == "abc-1"
    assert invite_code("discord.com/invite/XyZ/") == "XyZ"
    for bad in ["https://evil.com/discord.gg/a", "https://discord.gg.evil.com/a", "https://discord.gg/", "discord.gg/a?x=1", "discord.gg/../users"]:
        assert invite_code(bad) is None, bad


def test_approve_protocol():
    assert approve.request_message(5, "silly", 30) == "### 管理員已批准補償申請\n- 申請：`5`\n- 種類：`silly`\n- 金額：`30`"
    assert approve.result_code("### 已執行補償，系統完成入帳\n- 狀態碼：200") == 200
    assert approve.result_code("### 補償執行失敗\n- 狀態碼: `500`") == 500
    assert approve.result_code("狀態碼：200") is None
    assert approve.result_code("大家好") is None


def test_emoji():
    assert parse_emoji("") is None and parse_emoji(":smile:") is None and parse_emoji("abc") is None
    assert parse_emoji("🎫").name == "🎫" and parse_emoji("1️⃣").name == "1️⃣"
    c = parse_emoji("<a:yes:123456789012345678>")
    assert (c.id, c.animated, c.name) == (123456789012345678, True, "yes")


def test_texts_single_pass(tmp_path):
    f = tmp_path / "t.toml"
    f.write_text('[a]\nx = "hi {name}, {other}"\n')
    t = Texts(f)
    assert t.f("a.x", name="{other}", other="O") == "hi {other}, O"
    assert t.t("a.missing") == "a.missing"
    f.write_text("[broken")
    with pytest.raises(Exception):
        t.reload()
    assert t.t("a.x").startswith("hi")  # 重載失敗保留舊內容


def test_permissions(tmp_path):
    p = tmp_path / "p.json"
    base = {"super_admins": ["1"], "admins": [], "supports": [], "admin_roles": ["50"], "support_roles": ["60"],
            "prefix_min_level": "super", "actions": {"close": "support"}}
    p.write_text(json.dumps(base))
    perms = Permissions(p)
    assert perms.level_of(1, []) == Level.SUPER and perms.level_of(2, [50]) == Level.ADMIN
    assert perms.level_of(3, [60]) == Level.SUPPORT and perms.level_of(4, []) == Level.NONE
    assert perms.required("close") == Level.SUPPORT and perms.required("whatever") == Level.SUPER
    p.write_text(json.dumps({**base, "supports": ["9"]}))  # 手動編輯後，指令寫入不可蓋掉
    perms.update(lambda d: d["admins"].append(7))
    saved = json.loads(p.read_text())
    assert saved["supports"] == ["9"] and saved["admins"] == ["7"]
    p.write_text(json.dumps({**base, "super_admins": []}))
    with pytest.raises(ValueError):
        perms.reload()
    assert perms.level_of(1, []) == Level.SUPER


def test_store_numbering_and_atomic_update(tmp_path):
    s = Store(tmp_path, start_number=351)
    assert s.reserve_id() == "T000351"
    t = Ticket(id="T000352", kind="other", status="open", guild_id=1, opener_id=2, opener_name="u", thread_id=3, created_at=1)
    s.insert(t)
    assert Store(tmp_path, start_number=1).next_ticket == 353  # 不會撞號
    assert s.raise_start(300) == 352 and s.raise_start(900) == 900
    assert s.update("T000352", lambda x: False) is None
    s.update("T000352", lambda x: setattr(x, "status", "closing"))
    assert Store(tmp_path).get("T000352").status == "open"  # 關單到一半中斷 → 還原
