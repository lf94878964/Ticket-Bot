import json, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import pytest
from core.perms import Level, Permissions
from core.store import Store, Ticket
from core.texts import LANGS, Texts, lang_of
from tickets import panel, stats

texts = Texts(ROOT / "texts" / "zh-TW.toml")
VAR = re.compile(r"\{\w+\}")


def test_lang_of():
    assert [lang_of(x) for x in ("zh-TW", "zh-CN", "ja", "en-US", "en-GB", "ko", "")] == ["zh-TW", "zh-CN", "ja", "en", "en", "en", "zh-TW"]


@pytest.mark.parametrize("lang", LANGS[1:])
def test_translations(lang):
    """翻譯檔的 key、代入變數、清單長度要和繁中一致，且不超過 Discord 長度限制。"""
    table = texts.tables[lang]
    for section, entries in table.items():
        for key, value in entries.items():
            src = texts.table[section][key]
            if section == "replies":
                assert set(value) == set(src)
                continue
            if isinstance(src, list):
                assert len(value) == len(src) and all(len(v) <= 100 for v in value)
                continue
            assert set(VAR.findall(value)) == set(VAR.findall(src)), f"{section}.{key}"
            limit = 45 if key.startswith("modal_") or (section, key) in {
                ("appeal", "reason"), ("appeal", "special_reason"), ("appeal", "evidence"), ("appeal", "note"),
                ("comp", "target"), ("comp", "period"), ("comp", "amount"), ("comp", "amount_yuzu"), ("comp", "amount_silly"),
                ("comp", "evidence"), ("partner", "invite"), ("partner", "promo"), ("other", "subject"), ("other", "detail"),
                ("other", "evidence"), ("feedback", "question"), ("common", "agree_label")} else \
                80 if key.startswith("btn_") or key == "confirm" else \
                100 if key.endswith("_desc") or "agree" in key or key == "select" else \
                256 if key == "title" else 4096 if (section, key) == ("panel", "body") else 2000
            assert len(value.rstrip()) <= limit, f"{lang} {section}.{key} 太長 ({len(value)})"
    for section in ("panel", "common", "appeal", "comp", "partner", "other", "feedback", "kind", "field", "replies"):
        missing = set(texts.table[section]) - set(table[section]) - {"thumbnail", "waiting"}
        assert not missing, f"{lang} {section} 缺少 {missing}"


def _ticket(i, **kw):
    base = dict(id=f"T{i:06d}", kind="other", status="closed", guild_id=1, opener_id=i, opener_name="u", thread_id=i, created_at=1000)
    return Ticket(**{**base, **kw})


def test_stats():
    out = stats.build([_ticket(1, closed_at=4600, rating=5, assignee=9, first_response_at=1600),
                       _ticket(2, status="open")], 7, 5000)
    assert "開單：2　結案：1" in out and "未認領 1" in out and "10 分" in out and "1 小時" in out and "<@9>：結案 1" in out
    assert "無資料" in stats.build([], 7, 5000)


def test_reservation_blocks_second_open(tmp_path):
    class Bot:
        store = Store(tmp_path)
        cfg = type("C", (), {"max_open_per_type": 1})
    Bot.texts = texts
    assert panel.blocked_reason(Bot, 5, "appeal") is None
    Bot.store.creating[(5, "appeal")] = 1
    assert panel.blocked_reason(Bot, 5, "special")  # 特殊事由與申訴算同一類
    assert panel.blocked_reason(Bot, 5, "comp") is None


def test_new_actions_default_to_admin(tmp_path):
    """舊的 permissions.json 沒有新 key，也要能用。"""
    p = tmp_path / "p.json"
    p.write_text(json.dumps({"super_admins": ["1"], "prefix_min_level": "super", "actions": {}}))
    perms = Permissions(p)
    assert perms.required("stats") == Level.ADMIN and perms.required("reply_manage") == Level.ADMIN
    assert perms.required("panel") == Level.SUPER
