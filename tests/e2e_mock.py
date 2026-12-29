"""端到端測試：機器人在同一個行程內連到「模擬的 Discord」(REST + Gateway)，跑完整客服單流程。
用法: python3 tests/e2e_mock.py
"""
import asyncio, datetime, itertools, json, logging, os, pathlib, re, shutil, sys, tempfile, time
from aiohttp import web, WSMsgType

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
for k in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy", "ALL_PROXY", "all_proxy"):
    os.environ.pop(k, None)
os.environ["NO_PROXY"] = "127.0.0.1"

PORT = 18766
BASE = f"http://127.0.0.1:{PORT}"
GUILD, APP = 900000000000000001, 900000000000000002
BOT = APP
PANEL, BACKEND, ROLE = 1442072577886654637, 1467036762076348478, 1441247949169365133
USER, STAFF, OWNER, USER2 = 500000000000000001, 500000000000000002, 1356782484565790840, 500000000000000003
ADMIN, MAINBOT = 500000000000000004, 800000000000000001

ids = itertools.count(700000000000000000)
channels, messages, members_of, files, callbacks, originals, commands = {}, {}, {}, {}, {}, {}, []
removed, unknown, guild_bans = [], [], []
locales = {}  # 使用者 → 介面語言
eph = []  # 私密訊息上出現過的元件 (最新在後)
members = {USER: [], STAFF: [ROLE], OWNER: [], USER2: [], ADMIN: [], MAINBOT: []}
state = {"ws": None, "seq": 0}
ban_list = {"bans": []}


def now_iso(): return datetime.datetime.now(datetime.timezone.utc).isoformat()
def user_obj(uid): return {"id": str(uid), "username": f"user{uid % 1000}", "discriminator": "0", "avatar": None, "global_name": None, "bot": uid in (BOT, MAINBOT)}


def add_channel(cid, ctype, name, parent=None):
    channels[cid] = {"id": str(cid), "type": ctype, "name": name, "guild_id": str(GUILD), "position": 0,
                     "parent_id": str(parent) if parent else None, "permission_overwrites": []}
    if ctype in (11, 12):
        channels[cid].update(owner_id=str(BOT), message_count=0, member_count=1, thread_metadata={
            "archived": False, "auto_archive_duration": 10080, "archive_timestamp": now_iso(),
            "create_timestamp": now_iso(), "locked": False})
    messages.setdefault(cid, [])
    members_of.setdefault(cid, set())


add_channel(PANEL, 0, "panel"); add_channel(BACKEND, 0, "backend")


async def read_body(req):
    if req.content_type.startswith("multipart/"):
        body, ups = {}, []
        async for part in await req.multipart():
            data = await part.read()
            if part.name == "payload_json": body = json.loads(data)
            else: ups.append((part.filename, bytes(data)))
        return body, ups
    return (await req.json() if req.can_read_body else {}), []


def build_message(cid, body, ups, author=BOT):
    mid = next(ids)
    atts = []
    for name, data in ups:
        aid = next(ids); files[str(aid)] = data
        atts.append({"id": str(aid), "filename": name, "size": len(data), "url": f"{BASE}/cdn/{aid}",
                     "proxy_url": f"{BASE}/cdn/{aid}", "content_type": "image/png"})
    return {"id": str(mid), "channel_id": str(cid), "author": user_obj(author), "content": body.get("content") or "",
            "embeds": [{"type": "rich", **e} for e in body.get("embeds") or []], "components": body.get("components") or [],
            "attachments": atts, "timestamp": now_iso(), "edited_timestamp": None, "type": 0, "pinned": False, "tts": False,
            "mention_everyone": False, "mentions": [], "mention_roles": [], "flags": 0, "allowed": body.get("allowed_mentions")}


def make_message(cid, body, ups, author=BOT):
    m = build_message(cid, body, ups, author)
    if channels.get(cid, {}).get("thread_metadata", {}).get("archived"):  # 像 Discord 一樣：對封存討論串發訊息會讓它重新開啟
        channels[cid]["thread_metadata"]["archived"] = False
    messages.setdefault(cid, []).append(m)
    return m


async def api(req):
    p = req.path.removeprefix("/api/").split("/")
    m = req.method
    body, ups = await read_body(req)
    J = lambda d, status=200: web.Response(body=json.dumps(d).encode(), status=status, headers={"Content-Type": "application/json"})
    nf = lambda: J({"message": "Unknown", "code": 10000}, status=404)
    if p[0] == "users" and p[1] == "@me" and len(p) == 2: return J(user_obj(BOT))
    if p[0] == "users" and p[1] == "@me" and p[2] == "channels":
        uid = int(body["recipient_id"]); cid = uid + 1000
        messages.setdefault(cid, []); return J({"id": str(cid), "type": 1, "recipients": [user_obj(uid)]})
    if p[0] == "users": return J(user_obj(int(p[1])))
    if p[0] == "oauth2": return J({"id": str(APP), "name": "t", "icon": None, "description": "", "bot_public": False, "bot_require_code_grant": False, "owner": user_obj(OWNER), "verify_key": "x", "flags": 0})
    if p[0] == "applications":
        commands.append(body)
        return J([{**c, "id": str(next(ids)), "application_id": str(APP), "version": "1", "type": c.get("type", 1), "guild_id": p[3]} for c in body])
    if p[0] == "invites":
        code = p[1]
        if code == "missing": return nf()
        return J({"type": 0, "code": code, "guild": {"id": "123", "name": "測試伺服器", "features": []}, "channel": {"id": "1", "name": "g", "type": 0},
                  "approximate_member_count": 42, "expires_at": "2027-01-01T00:00:00+00:00" if code == "temp" else None})
    if p[0] == "guilds":
        if len(p) == 2: return J(guild_payload())
        if p[2] == "members":
            uid = int(p[3])
            return J({"user": user_obj(uid), "roles": [str(r) for r in members[uid]], "joined_at": now_iso(), "flags": 0}) if uid in members else nf()
        if p[2] == "bans": guild_bans.append(int(p[3])); return web.Response(status=204)
    if p[0] == "channels":
        cid = int(p[1])
        if len(p) == 2:
            if cid not in channels: return nf()
            if m == "PATCH": channels[cid].setdefault("thread_metadata", {}).update(body); return J(channels[cid])
            if m == "DELETE": return J(channels.pop(cid))
            return J(channels[cid])
        if p[2] == "threads":
            tid = next(ids); add_channel(tid, body["type"], body["name"], cid); return J(channels[tid])
        if p[2] == "thread-members":
            uid = int(p[3])
            if uid not in members: return nf()
            if m == "PUT": members_of[cid].add(uid)
            else: members_of[cid].discard(uid); removed.append((cid, uid))
            return web.Response(status=204)
        if p[2] == "messages":
            if len(p) == 3 and m == "POST": return J(make_message(cid, body, ups))
            if len(p) == 3:
                q = req.query
                lst = sorted(messages.get(cid, []), key=lambda x: int(x["id"]))
                if "after" in q: lst = [x for x in lst if int(x["id"]) > int(q["after"])][:int(q.get("limit", 100))]
                if "before" in q: lst = [x for x in lst if int(x["id"]) < int(q["before"])]
                return J(list(reversed(lst[-int(q.get("limit", 100)):])))
            found = next((x for x in messages.get(cid, []) if x["id"] == p[3]), None)
            if not found: return nf()
            if len(p) == 5 and p[4] == "threads":
                tid = int(found["id"]); add_channel(tid, 11, body["name"], cid); return J(channels[tid])
            if m == "PATCH": found.update({k: v for k, v in body.items() if k in ("content", "embeds", "components")})
            return J(found)
    if p[0] == "interactions":
        callbacks[p[2]] = body
        if body.get("type") in (4, 7): eph.append(body.get("data", {}).get("components") or [])
        return J({"interaction": {"id": p[1], "type": body.get("type")}})
    if p[0] == "webhooks":  # 編輯原始回應 / followup：存起來，並回傳完整訊息
        originals[p[2]] = body
        if body.get("components") is not None: eph.append(body["components"])
        msg = build_message(int(os.environ.get("_CH", "0")) or PANEL, body, ups)
        return J(msg)
    unknown.append(f"{m} {req.path}")
    return nf()


def guild_payload():
    role = lambda i, n: {"id": str(i), "name": n, "permissions": "0", "position": 0, "color": 0, "hoist": False, "managed": False, "mentionable": True}
    return {"id": str(GUILD), "name": "G", "unavailable": False, "owner_id": str(OWNER), "roles": [role(GUILD, "@everyone"), role(ROLE, "support")],
            "emojis": [], "stickers": [], "features": [], "channels": [channels[PANEL], channels[BACKEND]], "threads": [],
            "members": [{"user": user_obj(BOT), "roles": [], "joined_at": now_iso(), "flags": 0}], "member_count": 6, "large": False, "joined_at": now_iso(),
            "voice_states": [], "presences": [], "stage_instances": [], "guild_scheduled_events": [], "premium_tier": 0,
            "preferred_locale": "zh-TW", "verification_level": 0, "afk_timeout": 300}


async def cdn(req): return web.Response(body=files[req.match_info["id"]], content_type="image/png")
async def bans(req): return web.json_response(ban_list)


async def gateway(req):
    ws = web.WebSocketResponse(); await ws.prepare(req)
    await ws.send_json({"op": 10, "d": {"heartbeat_interval": 30000}})
    async for msg in ws:
        if msg.type != WSMsgType.TEXT: break
        op = json.loads(msg.data)["op"]
        if op == 1: await ws.send_json({"op": 11})
        if op == 2:
            state["ws"] = ws
            await dispatch("READY", {"v": 10, "session_id": "s", "resume_gateway_url": f"ws://127.0.0.1:{PORT}/gw", "user": user_obj(BOT),
                                     "guilds": [{"id": str(GUILD), "unavailable": True}], "application": {"id": str(APP), "flags": 0}})
            await dispatch("GUILD_CREATE", guild_payload())
    return ws


async def dispatch(t, d):
    state["seq"] += 1
    await state["ws"].send_json({"op": 0, "t": t, "s": state["seq"], "d": d})


async def until(cond, what, timeout=40):
    end = time.time() + timeout
    while time.time() < end:
        if (v := cond()): return v
        await asyncio.sleep(0.05)
    if os.environ.get("DUMP"):
        for t in asyncio.all_tasks():
            t.print_stack(limit=6)
    raise AssertionError(f"逾時: {what}\n未知路由: {unknown}")


async def interact(uid, kind, data, channel=PANEL, source=None):
    iid = next(ids); token = f"tok{iid}"
    d = {"id": str(iid), "application_id": str(APP), "token": token, "type": kind, "data": data, "channel_id": str(channel), "version": 1, "attachment_size_limit": 10485760, "locale": locales.get(uid, "zh-TW"),
         "channel": channels.get(channel) or {"id": str(channel), "type": 1, "recipients": [user_obj(uid)]}}
    if channel == uid + 1000: d["user"] = user_obj(uid)
    else: d["guild_id"] = str(GUILD); d["member"] = {"user": user_obj(uid), "roles": [str(r) for r in members.get(uid, [])], "permissions": "0", "flags": 0, "joined_at": now_iso()}
    if kind == 3:  # 元件互動一定帶有所在訊息 (DynamicItem 會用它重建 view)
        cid = data["custom_id"]
        comps = next((c for c in reversed(eph) if cid in list(find_ids(c))), None)
        if comps is not None:
            d["message"] = {**build_message(channel, {"components": comps}, []), "flags": 64}
        else:
            allm = sorted((m for ms in messages.values() for m in ms), key=lambda m: int(m["id"]), reverse=True)
            d["message"] = next(m for m in allm if cid in list(find_ids(m["components"])))
    if source: d["message"] = source  # 從訊息按鈕開的 modal，Discord 會附上原訊息
    os.environ["_CH"] = str(channel)
    await dispatch("INTERACTION_CREATE", d)
    await until(lambda: token in callbacks, f"callback {str(data)[:100]}")
    cb = callbacks[token]
    if cb["type"] in (5, 6):  # deferred：等最後一次編輯
        return await until(lambda: originals.get(token), f"edit {str(data)[:100]}")
    return cb


def click(uid, cid, **kw): return interact(uid, 3, {"custom_id": cid, "component_type": 2}, **kw)


def submit(uid, modal_cb, texts, upload=None, **kw):
    """依 modal 定義產生送出內容 (與 Discord 實際送出的格式一致)。"""
    mdata = modal_cb["data"]; resolved = {}; comps = []
    for lab in mdata["components"]:
        if lab["type"] != 18: continue
        c = lab["component"]
        if c["type"] == 4: item = {**{"type": 4, "id": 2, "custom_id": c["custom_id"]}, "value": texts.get(c["custom_id"], c.get("value", ""))}
        elif c["type"] == 19:
            vals = []
            for name, size in (upload or []):
                aid = str(next(ids)); files[aid] = b"\x89PNG" + b"0" * (size - 4); vals.append(aid)
                resolved[aid] = {"id": aid, "filename": name, "size": size, "url": f"{BASE}/cdn/{aid}", "proxy_url": f"{BASE}/cdn/{aid}", "content_type": "image/png"}
            item = {"type": 19, "id": 2, "custom_id": c["custom_id"], "values": vals}
        elif c["type"] == 22: item = {"type": 22, "id": 2, "custom_id": c["custom_id"], "values": [o["value"] for o in c["options"]]}
        else: continue
        comps.append({"type": 18, "id": 1, "component": item})
    return interact(uid, 5, {"custom_id": mdata["custom_id"], "components": comps, "resolved": {"attachments": resolved}}, **kw)


def find_ids(obj):
    if isinstance(obj, dict):
        if "custom_id" in obj: yield obj["custom_id"]
        for v in obj.values(): yield from find_ids(v)
    elif isinstance(obj, list):
        for v in obj: yield from find_ids(v)


def cid_of(resp, prefix): return next(c for c in find_ids(resp) if c.startswith(prefix))
def text_of(resp): return resp.get("content") or resp.get("data", {}).get("content", "")
def threads(): return [c for c in channels.values() if c["type"] == 12]
def closed(th): md = channels[th]["thread_metadata"]; return md.get("locked") and md.get("archived")


async def say(uid, channel, content):
    await dispatch("MESSAGE_CREATE", {"id": str(next(ids)), "channel_id": str(channel), "guild_id": str(GUILD), "content": content,
        "author": user_obj(uid), "member": {"roles": [str(r) for r in members.get(uid, [])], "joined_at": now_iso(), "flags": 0}, "timestamp": now_iso(),
        "edited_timestamp": None, "tts": False, "mention_everyone": False, "mentions": [], "mention_roles": [], "attachments": [], "embeds": [], "pinned": False, "type": 0})


async def bot_reply(channel, content, author=None):
    await say(author or MAINBOT, channel, content)


async def new_comp(uid, kind, amount):
    r = await click(uid, "panel:comp")
    modal = await interact(uid, 3, {"custom_id": "comp_type:s", "component_type": 3, "values": [str(kind)]})
    assert modal["type"] == 9
    r = await submit(uid, modal, {"target": "t", "period": "", "amount": amount}, upload=[("a.png", 100)])
    before = len(threads())
    await click(uid, cid_of(r, "confirm:"))
    assert len(threads()) == before + 1
    th = int(threads()[-1]["id"])
    return threads()[-1]["name"].split("-")[0], th


async def scenario(data_dir, tmp):
    def ticket(tid): return json.loads((data_dir / "ticket" / tid / "ticket.json").read_text())
    def contents(th): return [m["content"] for m in messages[th]]
    def has_button(th, cid): return any(cid in list(find_ids(m["components"])) for m in messages[th])
    success = "### 已執行補償，系統完成入帳\n- 狀態碼：200"

    await until(lambda: messages[PANEL] and commands, "面板與指令註冊")
    assert len([c for c in find_ids(messages[PANEL][0]["components"]) if c.startswith("panel:")]) == 4
    assert "lang:panel" in list(find_ids(messages[PANEL][0]["components"]))
    assert {c["name"] for c in commands[0]} == {"客服", "客服管理"}
    print("✓ 啟動、面板、slash 指令同步")
    await say(OWNER, PANEL, "help"); await asyncio.sleep(2); print("MSGS", [m["content"][:20] for m in messages[PANEL]], flush=True)

    # --- 違規申訴 ---
    ban_list["bans"] = [{"user_id": str(USER), "reason": "洗版", "punished_at": int(time.time()) - 3600}]
    r = await click(USER, "panel:appeal")
    modal = await click(USER, cid_of(r, "ap_form:"))
    assert modal["type"] == 9 and len(modal["data"]["components"]) <= 5
    r = await submit(USER, modal, {"reason": "太短"}); assert "30" in text_of(r), r
    modal = await click(USER, cid_of(r, "ap_form:"))
    r = await submit(USER, modal, {"reason": "理由" * 20}, upload=[("big.png", 9 * 1024 * 1024)]); assert "8MB" in text_of(r), r
    modal = await click(USER, cid_of(r, "ap_form:"))
    r = await submit(USER, modal, {"reason": "理由" * 20, "note": "備註"}, upload=[("../證 據.png", 2000)])
    r = await click(USER, cid_of(r, "confirm:"))
    assert "已建立" in text_of(r), r
    th = int(threads()[0]["id"])
    assert USER in members_of[th] and "T000351" in channels[th]["name"]
    a = messages[th][0]["allowed"]
    assert str(ROLE) in map(str, a["roles"]) and "everyone" not in a.get("parse", []), a
    assert ticket("T000351")["attachments"][0]["size"] == 2000 and messages[BACKEND]
    print("✓ 申訴開單")
    r = await click(USER, "panel:appeal"); assert "尚未結案" in text_of(r), r

    r = await click(USER, "close:T000351", channel=th); assert "無權" in text_of(r)
    r = await click(STAFF, "close:T000351", channel=th); assert "close_yes:T000351" in list(find_ids(r))
    await say(STAFF, th, "claim"); await asyncio.sleep(0.5); assert not any("接手" in c for c in contents(th))  # 客服預設不能用前綴
    await say(OWNER, th, "claim"); await until(lambda: ticket("T000351")["assignee"] == OWNER, "claim")
    await interact(STAFF, 2, {"id": "1", "guild_id": str(GUILD), "name": "客服", "type": 1, "options": [{"name": "發送", "type": 1, "options": [{"name": "內容", "type": 3, "value": "處理中"}]}]}, channel=th)
    assert any("處理中" in (e.get("description") or "") for m in messages[th] for e in m["embeds"])
    await click(STAFF, "close_yes:T000351", channel=th)
    await until(lambda: closed(th), "關單完成", 120)
    assert (th, USER) in removed and ticket("T000351")["status"] == "closed"
    html = (data_dir / "ticket/T000351/transcript.html").read_text()
    assert "chatlog" in html, "應使用 chat_exporter，而非簡易版"
    assert "data:image/png;base64," in html
    dm = messages[USER + 1000][-1]
    assert dm["attachments"] and len(list(find_ids(dm["components"]))) == 5
    assert any(a["filename"] == "T000351.html" for m in messages[BACKEND] for a in m["attachments"])
    print("✓ 關單 / chat_exporter 紀錄 / 後台 / 私訊 / 鎖定並封存")

    original = dm["content"]
    r = await click(USER, "rate:T000351:4", channel=USER + 1000); assert r["type"] == 7
    rated = r["data"]["content"]
    assert rated.startswith(original) and "⭐⭐⭐⭐" in rated, rated
    dm["content"] = rated  # 模擬 Discord 已更新該訊息
    r2 = await click(USER, "rate:T000351:1", channel=USER + 1000); assert "已填寫過" in text_of(r2)
    modal = await click(USER, "survey:T000351", channel=USER + 1000); assert modal["type"] == 9
    survey = "  服務很好\n<@everyone> 原文保留  "
    r = await submit(USER, modal, {"survey": survey}, channel=USER + 1000, source=dm)
    assert r["data"]["content"].startswith(rated) and "問卷已送出" in r["data"]["content"], r
    await until(lambda: ticket("T000351")["log_thread_id"] and messages[ticket("T000351")["log_thread_id"]], "問卷討論串")
    assert messages[ticket("T000351")["log_thread_id"]][-1]["content"] == survey
    r = await click(USER, "survey:T000351", channel=USER + 1000); assert "已填寫過" in text_of(r)
    print("✓ 評分與問卷 (各限一次)")

    # --- 不可申訴 → 特殊事由 ---
    ban_list["bans"] = [{"user_id": USER, "reason": "詐騙 不可申訴", "punished_at": int(time.time())}]
    r = await click(USER, "panel:appeal"); assert "駁回" in text_of(r)
    modal = await click(USER, cid_of(r, "ap_form:"))
    assert any(c["type"] == 10 for c in modal["data"]["components"])
    r = await submit(USER, modal, {"reason": "短" * 49}); assert "50" in text_of(r)
    print("✓ 不可申訴 → 特殊事由欄位字數限制")

    # --- 補償 ---
    r = await click(USER, "panel:comp"); assert "comp_type:s" in list(find_ids(r))
    modal = await interact(USER, 3, {"custom_id": "comp_type:s", "component_type": 3, "values": ["1"]})
    assert modal["type"] == 9 and len(modal["data"]["components"]) == 5
    r = await submit(USER, modal, {"target": "我", "amount": "12a"}, upload=[("a.png", 100)]); assert "數字" in text_of(r)
    modal = await click(USER, cid_of(r, "comp_edit:"))
    r = await submit(USER, modal, {"target": "我", "amount": "500"}); assert "附件" in text_of(r)
    modal = await click(USER, cid_of(r, "comp_edit:"))
    r = await submit(USER, modal, {"target": "我", "amount": "500"}, upload=[("a.png", 100)])
    confirm = cid_of(r, "confirm:")
    await click(USER, confirm)
    r = await click(USER, confirm); assert "失效" in text_of(r), "連點不可開兩張"
    assert len(threads()) == 2
    print("✓ 補償開單")

    # --- 合作 ---
    r = await click(USER, "panel:partner")
    modal = await click(USER, cid_of(r, "pt_form:"))
    for link, word in [("https://example.com/x", "官方"), ("discord.gg/temp", "永久"), ("discord.gg/missing", "無法讀取")]:
        r = await submit(USER, modal, {"invite": link, "promo": "宣傳"}); assert word in text_of(r), r
        modal = await click(USER, cid_of(r, "pt_form:"))
    r = await submit(USER, modal, {"invite": "https://discord.gg/good", "promo": "宣" * 1500})
    r = await click(USER, cid_of(r, "confirm:")); assert "已建立" in text_of(r)
    print("✓ 合作邀請驗證與開單")

    # --- 其他 + 退群 ---
    r = await click(USER2, "panel:other")
    modal = await click(USER2, cid_of(r, "ot_form:"))
    r = await submit(USER2, modal, {"subject": "s", "detail": "d"})
    await click(USER2, cid_of(r, "confirm:"))
    tid = "T000354"; th = ticket(tid)["thread_id"]
    del members[USER2]
    await dispatch("GUILD_MEMBER_REMOVE", {"guild_id": str(GUILD), "user": user_obj(USER2)})
    await until(lambda: any(f"lban:{tid}" in list(find_ids(m["components"])) for m in messages[th]), "退群通知")
    r = await click(STAFF, f"lban:{tid}", channel=th); assert f"lban_yes:{tid}" in list(find_ids(r))
    await click(STAFF, f"lban_yes:{tid}", channel=th)
    await until(lambda: ticket(tid)["status"] == "closed" and closed(th), "停權關單", 120)
    assert "開單期間退出伺服器" in ticket(tid)["close_reason"]
    assert str(USER2) in json.loads((data_dir / "staff.json").read_text())["suspended"] and not guild_bans
    members[USER2] = []
    r = await click(USER2, "panel:other"); assert "停止使用" in text_of(r)
    print("✓ 退群偵測與停權關單")

    # --- 重載：權限、起始編號 ---
    perms = json.loads((tmp / "permissions.json").read_text()); perms["admins"] = [str(ADMIN)]
    (tmp / "permissions.json").write_text(json.dumps(perms))
    (tmp / "config.toml").write_text((tmp / "config.toml").read_text().replace("start_number = 351", "start_number = 900"))
    await say(OWNER, PANEL, "reload")
    await until(lambda: any("T000900" in m["content"] for m in messages[PANEL]), "reload")

    # 投票補償 (種類 index 2) 沒有批准按鈕
    tid, th = await new_comp(ADMIN, 2, "5")
    assert tid == "T000900" and not has_button(th, f"capprove:{tid}"), tid
    await click(STAFF, f"close:{tid}", channel=th); await click(STAFF, f"close_yes:{tid}", channel=th)
    await until(lambda: closed(th), "close", 120)

    # 柚子幣：失敗 → 重批 → 成功 → 逾時自動關單
    U = 500000000000000010; members[U] = []
    tid, th = await new_comp(U, 0, "500")
    assert has_button(th, f"capprove:{tid}")
    r = await click(STAFF, f"capprove:{tid}", channel=th); assert "無權" in text_of(r)
    modal = await click(ADMIN, f"capprove:{tid}", channel=th)
    assert modal["data"]["components"][0]["component"]["value"] == "500"
    await submit(ADMIN, modal, {"amount": "450"}, channel=th)
    expected = f"### 管理員已批准補償申請\n- 申請：`{U}`\n- 種類：`yuzu`\n- 金額：`450`"
    assert contents(th).count(expected) == 1 and MAINBOT in members_of[th]
    r = await click(ADMIN, f"capprove:{tid}", channel=th); assert "等待" in text_of(r)
    await bot_reply(th, success, author=STAFF); await asyncio.sleep(0.5)
    assert ticket(tid)["compensation"]["status"] == "pending", "只接受主機器人"
    await bot_reply(th, "### 補償執行失敗\n- 狀態碼：500")
    await until(lambda: ticket(tid)["compensation"]["status"] == "failed", "failed")
    modal = await click(ADMIN, f"capprove:{tid}", channel=th)
    await submit(ADMIN, modal, {"amount": "450"}, channel=th)
    await bot_reply(th, success)
    await until(lambda: has_button(th, f"fu_done:{tid}"), "followup")
    r = await click(ADMIN, f"fu_done:{tid}", channel=th); assert "只有開單者" in text_of(r)
    await until(lambda: ticket(tid)["status"] == "closed" and closed(th), "自動關單", 60)
    assert "逾時" in ticket(tid)["close_reason"]
    print("✓ 批准補償：失敗重送、格式、只認主機器人、逾時自動關單")

    # 傻幣：開單者按「沒有問題」/「還有其他問題」/直接留言
    for n, choice in enumerate(("fu_done", "fu_more", "typed")):
        U = 500000000000000020 + n; members[U] = []
        tid, th = await new_comp(U, 1, "7")
        modal = await click(ADMIN, f"capprove:{tid}", channel=th)
        await submit(ADMIN, modal, {"amount": "7"}, channel=th)
        assert "`silly`" in contents(th)[-1]
        await bot_reply(th, success)
        await until(lambda: ticket(tid)["followup_deadline"], "followup")
        if choice == "typed": await say(U, th, "等一下，還有問題")
        else: await click(U, f"{choice}:{tid}", channel=th)
        if choice == "fu_done":
            await until(lambda: closed(th), "立即關單", 60)
        else:
            await asyncio.sleep(4)
            assert ticket(tid)["status"] == "open", choice
            await say(OWNER, th, "close 處理完成")  # 附原因的指令關單：回覆之後才鎖定封存
            await until(lambda: ticket(tid)["status"] == "closed" and closed(th), "prefix close", 60)
            await asyncio.sleep(1); assert closed(th), "關單後不可再被訊息重新開啟"
    print("✓ 立即關單 / 還有問題 / 直接留言 / 指令關單保持封存")
    await new_features(data_dir)
    assert not unknown, unknown


async def new_features(data_dir):
    def ticket(tid): return json.loads((data_dir / "ticket" / tid / "ticket.json").read_text())
    def slash(uid, group, name, channel, **opts):
        options = [{"name": k, "type": 3 if isinstance(v, str) else 4, "value": v} for k, v in opts.items()]
        return interact(uid, 2, {"id": "1", "guild_id": str(GUILD), "name": group, "type": 1,
                                 "options": [{"name": name, "type": 1, "options": options}]}, channel=channel)

    # 日文使用者
    J = 500000000000000030; members[J] = []; locales[J] = "ja"
    r = await click(J, "lang:panel"); assert "サポートチケット" in r["data"]["embeds"][0]["title"], r
    r = await click(J, "panel:other"); assert "入力してください" in text_of(r), r
    modal = await click(J, cid_of(r, "ot_form:")); assert modal["data"]["title"] == "その他"
    r = await submit(J, modal, {"subject": "s", "detail": "d"})
    assert "件名" in r["embeds"][0]["description"], r
    # 兩份草稿同時確認只能開一張
    r2 = await click(J, "panel:other"); modal = await click(J, cid_of(r2, "ot_form:"))
    r2 = await submit(J, modal, {"subject": "s2", "detail": "d2"})
    before = len(threads())
    await asyncio.gather(click(J, cid_of(r, "confirm:")), click(J, cid_of(r2, "confirm:")))
    await asyncio.sleep(1)
    assert len(threads()) == before + 1, "同類型只能開一張"
    th = int(threads()[-1]["id"]); tid = threads()[-1]["name"].split("-")[0]
    assert "スタッフ" in messages[th][0]["content"] and ticket(tid)["lang"] == "ja"
    assert ["主旨", "詳細說明"] == [f[0] for f in ticket(tid)["fields"]][:2], "客服端固定繁中"
    print("✓ 多語言 (日文) 與重複開單防護")

    # 認領按鈕
    r = await click(J, f"claim:{tid}", channel=th); assert "権限" in text_of(r), r
    r = await click(STAFF, f"claim:{tid}", channel=th); assert "已認領" in text_of(r), r
    r = await click(ADMIN, f"claim:{tid}", channel=th); assert str(STAFF) in text_of(r), r
    assert ticket(tid)["assignee"] == STAFF and any("担当します" in m["content"] for m in messages[th])
    print("✓ 認領按鈕")

    # 罐頭回覆
    await slash(STAFF, "客服", "範本", th, 名稱="補件")
    assert any("日時が分かる" in (e.get("description") or "") for m in messages[th] for e in m["embeds"])
    assert ticket(tid)["first_response_at"]
    r = await slash(STAFF, "客服管理", "範本新增", th, 名稱="自訂", 內容="x"); assert "無權" in r["content"], r
    r = await slash(ADMIN, "客服管理", "範本新增", th, 名稱="自訂", 內容="自訂內容"); assert "已儲存" in r["content"], r
    await say(OWNER, th, "tpl 自訂")
    await until(lambda: any("自訂內容" == e.get("description") for m in messages[th] for e in m["embeds"]), "custom reply")
    print("✓ 罐頭回覆")

    # 統計
    r = await slash(ADMIN, "客服管理", "統計", PANEL, 天數=7); assert "客服單統計" in r["content"] and "開單" in r["content"], r
    await say(OWNER, PANEL, "stats 30")
    await until(lambda: any("近 30 天" in m["content"] for m in messages[PANEL]), "stats")
    print("✓ 統計報表")

    # 討論串附件備份：超過紀錄檔內嵌上限的檔案也要保存
    aid = str(next(ids)); files[aid] = b"v" * (7 * 1024 * 1024)
    msg = make_message(th, {"content": "影片"}, [], author=J)
    msg["attachments"] = [{"id": aid, "filename": "video.mp4", "size": len(files[aid]), "url": f"{BASE}/cdn/{aid}",
                           "proxy_url": f"{BASE}/cdn/{aid}", "content_type": "video/mp4"}]
    await dispatch("MESSAGE_CREATE", {**msg, "guild_id": str(GUILD), "member": {"roles": [], "joined_at": now_iso(), "flags": 0}})
    saved = data_dir / "ticket" / tid / "attachments" / "thread" / f"{aid}_video.mp4"
    await until(lambda: saved.exists(), "即時備份")
    saved.unlink()  # 模擬離線期間漏收，關單時要補存
    await say(OWNER, th, "close 完成")
    await until(lambda: ticket(tid)["status"] == "closed" and closed(th), "close", 90)
    assert saved.stat().st_size == 7 * 1024 * 1024
    dm = messages[J + 1000][-1]
    assert "終了しました" in dm["content"], dm["content"]
    print("✓ 附件備份、日文結案私訊")


async def main():
    import yarl, discord
    app = web.Application(client_max_size=50 * 1024 * 1024)
    app.router.add_get("/gw", gateway); app.router.add_get("/cdn/{id}", cdn); app.router.add_get("/ban.json", bans)
    app.router.add_route("*", "/api/{tail:.*}", api)
    runner = web.AppRunner(app); await runner.setup(); await web.TCPSite(runner, "127.0.0.1", PORT).start()
    discord.gateway.DiscordWebSocket.DEFAULT_GATEWAY = yarl.URL(f"ws://127.0.0.1:{PORT}/gw")

    tmp = pathlib.Path(tempfile.mkdtemp())
    cfg = (ROOT / "config.example.toml").read_text().replace("https://dcapi.murasamebot.com/ban.json", f"{BASE}/ban.json")
    cfg = cfg.replace("start_number = 1 ", "start_number = 351 ").replace("main_bot_id = 0 ", f"main_bot_id = {MAINBOT} ").replace("auto_close_seconds = 30", "auto_close_seconds = 2").replace('action = "both"', 'action = "ticket"')
    cfg += f'\n[endpoints]\napi = "{BASE}/api"\n'
    (tmp / "config.toml").write_text(cfg)
    shutil.copy(ROOT / "permissions.example.json", tmp / "permissions.json")

    from core.bot import TicketBot
    from core.config import Config
    from core.perms import Permissions
    from core.store import Store
    from core.texts import Texts
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("discord").setLevel(logging.DEBUG); logging.getLogger("aiohttp.access").setLevel(logging.WARNING)
    c = Config.load(tmp / "config.toml")
    bot = TicketBot(c, Texts(ROOT / "texts/zh-TW.toml"), Permissions(tmp / "permissions.json"), Store(tmp / "data", c.start_number), tmp / "config.toml")
    orig = discord.gateway.DiscordWebSocket.received_message
    async def rm(self, msg):
        print('RECV', len(msg), flush=True); return await orig(self, msg)
    discord.gateway.DiscordWebSocket.received_message = rm
    task = asyncio.create_task(bot.start("test.token.value"))
    task.add_done_callback(lambda t: __import__("traceback").print_exception(t.exception()) if not t.cancelled() and t.exception() else None)
    try:
        await scenario(tmp / "data", tmp)
        print("全部通過")
    finally:
        await bot.close(); task.cancel()
        shutil.rmtree(tmp, ignore_errors=True)
        await runner.cleanup()

asyncio.run(main())
