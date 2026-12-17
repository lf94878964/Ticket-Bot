"""端到端測試：啟動模擬 Discord (REST + Gateway)，跑完整客服單流程。
用法: cargo build --features bot && python3 tests/e2e_mock.py   (需安裝 python/requirements.txt)
"""
import asyncio, datetime, itertools, json, os, pathlib, shutil, subprocess, sys, tempfile, time
from aiohttp import web, WSMsgType

ROOT = pathlib.Path(__file__).resolve().parent.parent
PORT = 18765
BASE = f"http://127.0.0.1:{PORT}"
GUILD, APP, BOT = 900000000000000001, 900000000000000002, 900000000000000002
PANEL, BACKEND, ROLE = 1442072577886654637, 1467036762076348478, 1441247949169365133
USER, STAFF, OWNER, USER2 = 500000000000000001, 500000000000000002, 1356782484565790840, 500000000000000003
ADMIN, MAINBOT = 500000000000000004, 800000000000000001

ids = itertools.count(700000000000000000)
channels, messages, members_of, files, callbacks, originals, commands = {}, {}, {}, {}, {}, {}, []
removed, unknown, guild_bans, members = [], [], [], {USER: [], STAFF: [ROLE], OWNER: [], USER2: [], ADMIN: [], MAINBOT: []}
state = {"ws": None, "seq": 0}
ban_list = {"bans": []}

def now_iso(): return datetime.datetime.now(datetime.timezone.utc).isoformat()
def user_obj(uid): return {"id": str(uid), "username": f"user{uid % 1000}", "discriminator": "0", "avatar": None, "global_name": None, "bot": uid in (BOT, MAINBOT)}

def add_channel(cid, ctype, name, parent=None):
    channels[cid] = {"id": str(cid), "type": ctype, "name": name, "guild_id": str(GUILD), "position": 0,
                     "parent_id": str(parent) if parent else None, "permission_overwrites": []}
    if ctype in (11, 12):
        channels[cid].update(owner_id=str(BOT), message_count=0, member_count=1,
            thread_metadata={"archived": False, "auto_archive_duration": 10080, "archive_timestamp": now_iso(), "create_timestamp": now_iso(), "locked": False})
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

def make_message(cid, body, ups, author=BOT):
    mid = next(ids)
    if cid in channels and channels[cid].get("thread_metadata", {}).get("archived"):
        channels[cid]["thread_metadata"]["archived"] = False
    atts = []
    for name, data in ups:
        aid = next(ids); files[str(aid)] = data
        atts.append({"id": str(aid), "filename": name, "size": len(data), "url": f"{BASE}/cdn/{aid}", "proxy_url": f"{BASE}/cdn/{aid}", "content_type": "image/png"})
    m = {"id": str(mid), "channel_id": str(cid), "author": user_obj(author), "content": body.get("content", ""),
         "embeds": [{"type": "rich", **e} for e in body.get("embeds", [])], "components": body.get("components", []), "attachments": atts,
         "timestamp": now_iso(), "edited_timestamp": None, "type": 0, "pinned": False, "tts": False,
         "mention_everyone": False, "mentions": [], "mention_roles": [], "flags": 0, "allowed": body.get("allowed_mentions")}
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
        messages.setdefault(cid, []); return J({"id": str(cid), "type": 1})
    if p[0] == "users": return J(user_obj(int(p[1])))
    if p[0] == "oauth2": return J({"id": str(APP), "name": "t", "icon": None, "description": "", "bot_public": False, "bot_require_code_grant": False, "owner": user_obj(OWNER), "verify_key": "x", "flags": 0, "summary": ""})
    if p[0] == "applications": commands.append(body); return J(body)
    if p[0] == "invites":
        code = p[1]
        if code == "missing": return nf()
        return J({"code": code, "guild": {"id": "123", "name": "測試伺服器"}, "approximate_member_count": 42,
                  "expires_at": "2027-01-01T00:00:00+00:00" if code == "temp" else None})
    if p[0] == "guilds":
        if len(p) == 2: return J({"id": str(GUILD), "name": "G", "icon": None, "owner_id": str(OWNER), "roles": [], "emojis": [], "stickers": [], "features": []})
        if p[2] == "members":
            uid = int(p[3])
            return J({"user": user_obj(uid), "roles": [str(r) for r in members[uid]], "joined_at": now_iso(), "flags": 0}) if uid in members else nf()
        if p[2] == "bans": guild_bans.append(int(p[3])); return web.Response(status=204)
        if p[2] == "roles": return J([])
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
    if p[0] == "interactions": callbacks[p[2]] = body; return web.Response(status=204)
    if p[0] == "webhooks": originals[p[2]] = body; return J({})
    unknown.append(f"{m} {req.path}")
    return nf()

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
            await dispatch("READY", {"v": 10, "session_id": "s", "resume_gateway_url": f"ws://127.0.0.1:{PORT}/gw",
                                     "user": user_obj(BOT), "guilds": [], "application": {"id": str(APP), "flags": 0}})
    return ws

async def dispatch(t, d):
    state["seq"] += 1
    await state["ws"].send_json({"op": 0, "t": t, "s": state["seq"], "d": d})

async def until(cond, what, timeout=40):
    end = time.time() + timeout
    while time.time() < end:
        if (v := cond()): return v
        await asyncio.sleep(0.05)
    raise AssertionError(f"逾時: {what}\n未知路由: {unknown}")

async def interact(uid, kind, data, channel=PANEL, message=None):
    iid = next(ids); token = f"tok{iid}"
    d = {"id": str(iid), "application_id": str(APP), "token": token, "type": kind, "data": data, "channel_id": str(channel)}
    if channel > 500000000000001000 or channel == uid + 1000: d["user"] = user_obj(uid)
    if channel == uid + 1000: d["user"] = user_obj(uid)
    else:
        d.pop("user", None); d["guild_id"] = str(GUILD); d["member"] = {"user": user_obj(uid), "roles": [str(r) for r in members.get(uid, [])]}
    if message: d["message"] = {"id": str(message)}
    await dispatch("INTERACTION_CREATE", d)
    await until(lambda: token in callbacks, f"callback {data}")
    cb = callbacks[token]
    if cb["type"] in (5, 6):  # deferred：等最後一次編輯
        def done():
            o = originals.get(token)
            return o if o and o.get("content") != "查詢中，請稍候。" else None
        return await until(done, f"edit {data}")
    return cb

def click(uid, cid, **kw): return interact(uid, 3, {"custom_id": cid, "component_type": 2}, **kw)

def submit(uid, cid, texts, upload=None, **kw):
    comps = [{"type": 18, "component": {"type": 4, "custom_id": k, "value": v}} for k, v in texts.items()]
    resolved = {}
    if upload:
        vals = []
        for name, size in upload:
            aid = str(next(ids)); files[aid] = b"\x89PNG" + b"0" * (size - 4); vals.append(aid)
            resolved[aid] = {"id": aid, "filename": name, "size": size, "url": f"{BASE}/cdn/{aid}", "content_type": "image/png"}
        comps.append({"type": 18, "component": {"type": 19, "custom_id": "evidence", "values": vals}})
    return interact(uid, 5, {"custom_id": cid, "components": comps, "resolved": {"attachments": resolved}}, **kw)

def find_ids(obj):
    if isinstance(obj, dict):
        if "custom_id" in obj: yield obj["custom_id"]
        for v in obj.values(): yield from find_ids(v)
    elif isinstance(obj, list):
        for v in obj: yield from find_ids(v)

def cid_of(resp, prefix): return next(c for c in find_ids(resp) if c.startswith(prefix))
def text_of(resp): return resp.get("content") or resp.get("data", {}).get("content", "")
def threads(): return [c for c in channels.values() if c["type"] == 12]

async def say(uid, channel, content):
    n = len(messages.get(channel, []))
    mid = next(ids)
    await dispatch("MESSAGE_CREATE", {"id": str(mid), "channel_id": str(channel), "guild_id": str(GUILD), "content": content,
                                      "author": user_obj(uid), "member": {"roles": [str(r) for r in members.get(uid, [])]}})
    return n

def closed(th):
    md = channels[th]["thread_metadata"]
    return md.get("locked") and md.get("archived")

async def bot_reply(channel, content, author=None):
    author = author or MAINBOT
    await dispatch("MESSAGE_CREATE", {"id": str(next(ids)), "channel_id": str(channel), "guild_id": str(GUILD), "content": content,
                                      "author": user_obj(author), "member": {"roles": []}})

async def new_comp(uid, kind, amount):
    await click(uid, "panel:comp")
    modal = await interact(uid, 3, {"custom_id": "comp_type", "component_type": 3, "values": [str(kind)]})
    r = await submit(uid, cid_of(modal, "comp_modal:"), {"target": "t", "period": "", "amount": amount}, upload=[("a.png", 100)])
    before = len(threads())
    await click(uid, cid_of(r, "confirm:"))
    th = int(threads()[-1]["id"]); assert len(threads()) == before + 1
    tid = threads()[-1]["name"].split("-")[0]
    return tid, th

async def approval_flow(data_dir, tmp, ticket):
    def contents(th): return [m["content"] for m in messages[th]]
    def has_button(th, cid): return any(cid in list(find_ids(m["components"])) for m in messages[th])
    success = "### 已執行補償，系統完成入帳\n- 狀態碼：200"

    # 重載：emoji、權限、起始編號
    perms = json.loads((tmp / "permissions.json").read_text()); perms["admins"] = [str(ADMIN)]
    (tmp / "permissions.json").write_text(json.dumps(perms))
    cfg = (tmp / "config.toml").read_text().replace("start_number = 351", "start_number = 900")
    (tmp / "config.toml").write_text(cfg)
    await say(OWNER, PANEL, "reload")
    await until(lambda: any("T000900" in m["content"] for m in messages[PANEL]), "reload")

    # 投票補償沒有批准按鈕
    tid, th = await new_comp(ADMIN, 2, "5")
    assert tid == "T000900" and not has_button(th, f"capprove:{tid}"), tid
    await click(STAFF, f"close:{tid}", channel=th); await click(STAFF, f"close_yes:{tid}", channel=th)
    await until(lambda: closed(th), "close", 120)

    # 柚子幣：失敗 → 重批 → 成功 → 逾時自動關單
    U = 500000000000000010
    members[U] = []
    tid, th = await new_comp(U, 0, "500")
    assert has_button(th, f"capprove:{tid}")
    r = await click(STAFF, f"capprove:{tid}", channel=th); assert "無權" in text_of(r)
    modal = await click(ADMIN, f"capprove:{tid}", channel=th)
    assert modal["data"]["components"][0]["component"]["value"] == "500"
    await submit(ADMIN, f"capprove_m:{tid}", {"amount": "450"}, channel=th)
    expected = f"### 管理員已批准補償申請\n- 申請：`{U}`\n- 種類：`yuzu`\n- 金額：`450`"
    assert contents(th).count(expected) == 1 and MAINBOT in members_of[th]
    r = await click(ADMIN, f"capprove:{tid}", channel=th); assert "等待" in text_of(r)
    await bot_reply(th, success, author=STAFF); await asyncio.sleep(0.5)
    assert ticket(tid)["compensation"]["status"] == "Pending", "只接受主機器人"
    await bot_reply(th, "### 補償執行失敗\n- 狀態碼：500")
    await until(lambda: ticket(tid)["compensation"]["status"] == "Failed", "failed")
    await click(ADMIN, f"capprove:{tid}", channel=th)
    await submit(ADMIN, f"capprove_m:{tid}", {"amount": "450"}, channel=th)
    await bot_reply(th, success)
    await until(lambda: has_button(th, f"fu_done:{tid}"), "followup")
    r = await click(ADMIN, f"fu_done:{tid}", channel=th); assert "只有開單者" in text_of(r)
    await until(lambda: ticket(tid)["status"] == "Closed" and closed(th), "自動關單", 60)
    assert "逾時" in ticket(tid)["close_reason"]
    print("✓ 批准補償：失敗重送、格式、只認主機器人、逾時自動關單")

    # 傻幣：開單者按「沒有問題」；另一張按「還有其他問題」不會自動關
    for n, choice in enumerate(("fu_done", "fu_more", "typed")):
        U = 500000000000000020 + n
        members[U] = []
        tid, th = await new_comp(U, 1, "7")
        await click(ADMIN, f"capprove:{tid}", channel=th)
        await submit(ADMIN, f"capprove_m:{tid}", {"amount": "7"}, channel=th)
        assert "`silly`" in contents(th)[-1]
        await bot_reply(th, success)
        await until(lambda: ticket(tid)["followup_deadline"], "followup")
        if choice == "typed": await say(U, th, "等一下，還有問題")
        else: await click(U, f"{choice}:{tid}", channel=th)
        if choice == "fu_done":
            await until(lambda: closed(th), "立即關單", 60)
        else:
            await asyncio.sleep(4)
            assert ticket(tid)["status"] == "Open", choice
            # 附原因的指令關單：回覆之後才鎖定封存
            await say(OWNER, th, "close 處理完成")
            await until(lambda: ticket(tid)["status"] == "Closed" and closed(th), "prefix close", 60)
            await asyncio.sleep(1); assert closed(th), "關單後不可再被訊息重新開啟"
    print("✓ 立即關單 / 還有問題 / 直接留言 / 指令關單保持封存")

async def scenario(data_dir):
    def ticket(tid): return json.loads((data_dir / "ticket" / tid / "ticket.json").read_text())
    await until(lambda: messages[PANEL] and commands, "面板與指令註冊")
    assert len(list(find_ids(messages[PANEL][0]["components"]))) == 4

    # --- 違規申訴 ---
    ban_list["bans"] = [{"user_id": str(USER), "reason": "洗版", "punished_at": int(time.time()) - 3600}]
    r = await click(USER, "panel:appeal")
    form = cid_of(r, "ap_form:")
    modal = await click(USER, form)
    assert modal["type"] == 9 and len(modal["data"]["components"]) <= 5
    mid = cid_of(modal, "ap_modal:")
    r = await submit(USER, mid, {"reason": "太短", "note": ""})
    assert "30" in text_of(r), r
    r = await submit(USER, mid, {"reason": "理由" * 20, "note": ""}, upload=[("big.png", 9 * 1024 * 1024)])
    assert "8MB" in text_of(r), r
    r = await submit(USER, mid, {"reason": "理由" * 20, "note": "備註"}, upload=[("../證 據.png", 2000)])
    r = await click(USER, cid_of(r, "confirm:"))
    assert "已建立" in text_of(r), r
    th = int(threads()[0]["id"])
    assert USER in members_of[th]
    assert messages[th][0]["allowed"] == {"roles": [str(ROLE)], "users": [str(USER)]}
    assert ticket("T000351")["attachments"][0]["size"] == 2000 and messages[BACKEND]
    print("✓ 申訴開單")
    r = await click(USER, "panel:appeal"); assert "尚未結案" in text_of(r), r

    # 一般使用者不能關單
    r = await click(USER, "close:T000351", channel=th); assert "無權" in text_of(r)
    r = await click(STAFF, "close:T000351", channel=th); assert "close_yes:T000351" in list(find_ids(r))
    # 指令：客服預設不能用前綴；總管理員在討論串免前綴
    n = await say(STAFF, th, "claim"); await asyncio.sleep(0.5); assert len(messages[th]) == n
    n = await say(OWNER, th, "claim"); await until(lambda: ticket("T000351")["assignee"] == OWNER, "claim")
    await interact(STAFF, 2, {"name": "客服", "options": [{"name": "發送", "options": [{"name": "內容", "value": "處理中"}]}]}, channel=th)
    await click(STAFF, "close_yes:T000351", channel=th)
    await until(lambda: channels[th]["thread_metadata"].get("locked"), "關單完成", 120)
    assert (th, USER) in removed and ticket("T000351")["status"] == "Closed"
    assert closed(th), channels[th]["thread_metadata"]
    html = (data_dir / "ticket/T000351/transcript.html").read_text()
    assert "chatlog" in html, "應使用 chat_exporter，而非簡易版"
    assert "data:image/png;base64," in html
    dm = messages[USER + 1000][-1]
    assert dm["attachments"] and len(list(find_ids(dm["components"]))) == 5
    assert any(a["filename"] == "T000351.html" for m in messages[BACKEND] for a in m["attachments"])
    print("✓ 關單 / chat_exporter 紀錄 / 後台 / 私訊")

    r = await click(USER, "rate:T000351:4", channel=USER + 1000); assert r["type"] == 7
    r2 = await click(USER, "rate:T000351:1", channel=USER + 1000); assert "已填寫過" in text_of(r2)
    r = await click(USER, "survey:T000351", channel=USER + 1000); assert r["type"] == 9
    survey = "  服務很好\n<@everyone> 原文保留  "
    await submit(USER, "survey_m:T000351", {"survey": survey}, channel=USER + 1000)
    await until(lambda: ticket("T000351")["log_thread_id"] and messages[ticket("T000351")["log_thread_id"]], "問卷討論串")
    assert messages[ticket("T000351")["log_thread_id"]][-1]["content"] == survey
    r = await click(USER, "survey:T000351", channel=USER + 1000); assert "已填寫過" in text_of(r)
    print("✓ 評分與問卷 (各限一次)")

    # --- 特殊事由 (超過期限) ---
    ban_list["bans"] = [{"user_id": USER, "reason": "詐騙 不可申訴", "punished_at": int(time.time())}]
    r = await click(USER, "panel:appeal")
    assert "駁回" in text_of(r)
    modal = await click(USER, cid_of(r, "ap_form:"))
    r = await submit(USER, cid_of(modal, "ap_modal:"), {"reason": "短" * 49}); assert "50" in text_of(r)
    print("✓ 不可申訴 → 特殊事由欄位字數限制")

    # --- 補償 ---
    r = await click(USER, "panel:comp"); assert "comp_type" in list(find_ids(r))
    modal = await interact(USER, 3, {"custom_id": "comp_type", "component_type": 3, "values": ["1"]})
    assert modal["type"] == 9 and len(modal["data"]["components"]) == 5
    mid = cid_of(modal, "comp_modal:")
    r = await submit(USER, mid, {"target": "我", "period": "", "amount": "12a"}, upload=[("a.png", 100)]); assert "數字" in text_of(r)
    r = await submit(USER, mid, {"target": "我", "period": "", "amount": "500"}); assert "附件" in text_of(r)
    r = await submit(USER, mid, {"target": "我", "period": "", "amount": "500"}, upload=[("a.png", 100)])
    confirm = cid_of(r, "confirm:")
    await click(USER, confirm)
    r = await click(USER, confirm); assert "失效" in text_of(r), "連點不可開兩張"
    assert len(threads()) == 2
    print("✓ 補償開單")

    # --- 合作 ---
    r = await click(USER, "panel:partner")
    form = cid_of(r, "pt_form:")
    mid = cid_of(await click(USER, form), "pt_modal:")
    for link, word in [("https://example.com/x", "官方"), ("discord.gg/temp", "永久"), ("discord.gg/missing", "無法讀取")]:
        r = await submit(USER, mid, {"invite": link, "promo": "宣傳"}); assert word in text_of(r), r
    r = await submit(USER, mid, {"invite": "https://discord.gg/good", "promo": "宣" * 1500})
    r = await click(USER, cid_of(r, "confirm:")); assert "已建立" in text_of(r)
    print("✓ 合作邀請驗證與開單")

    # --- 其他 + 退群 ---
    r = await click(USER2, "panel:other")
    mid = cid_of(await click(USER2, cid_of(r, "ot_form:")), "ot_modal:")
    r = await submit(USER2, mid, {"subject": "s", "detail": "d"})
    await click(USER2, cid_of(r, "confirm:"))
    tid = "T000354"; th = ticket(tid)["thread_id"]
    del members[USER2]
    await dispatch("GUILD_MEMBER_REMOVE", {"guild_id": str(GUILD), "user": user_obj(USER2)})
    await until(lambda: any(f"lban:{tid}" in list(find_ids(m["components"])) for m in messages[th]), "退群通知")
    r = await click(STAFF, f"lban:{tid}", channel=th); assert f"lban_yes:{tid}" in list(find_ids(r))
    await click(STAFF, f"lban_yes:{tid}", channel=th)
    await until(lambda: ticket(tid)["status"] == "Closed" and ticket(tid)["dm_failed"] is not None and channels[th]["thread_metadata"].get("locked"), "停權關單", 120)
    assert "開單期間退出伺服器" in ticket(tid)["close_reason"]
    assert str(USER2) in json.loads((data_dir / "staff.json").read_text())["suspended"] and not guild_bans
    members[USER2] = []
    r = await click(USER2, "panel:other"); assert "停止使用" in text_of(r)
    print("✓ 退群偵測與停權關單")
    await approval_flow(data_dir, data_dir.parent, ticket)
    assert not unknown, unknown

async def main():
    app = web.Application(client_max_size=50 * 1024 * 1024)
    app.router.add_get("/gw", gateway); app.router.add_get("/gw/", gateway)
    app.router.add_get("/cdn/{id}", cdn); app.router.add_get("/ban.json", bans)
    app.router.add_route("*", "/api/{tail:.*}", api)
    runner = web.AppRunner(app); await runner.setup(); await web.TCPSite(runner, "127.0.0.1", PORT).start()
    tmp = pathlib.Path(tempfile.mkdtemp())
    cfg = (ROOT / "config.example.toml").read_text().replace("https://dcapi.murasamebot.com/ban.json", f"{BASE}/ban.json")
    cfg += f'\n[endpoints]\napi = "{BASE}/api"\ngateway = "ws://127.0.0.1:{PORT}/gw"\n'
    cfg = cfg.replace("start_number = 1 ", "start_number = 351 ").replace("main_bot_id = 0 ", f"main_bot_id = {MAINBOT} ").replace("auto_close_seconds = 30", "auto_close_seconds = 2")
    (tmp / "config.toml").write_text(cfg)
    shutil.copy(ROOT / "permissions.example.json", tmp / "permissions.json")
    env = {**os.environ, "DISCORD_TOKEN": "test.token.value", "CONFIG_PATH": str(tmp / "config.toml"), "DATA_DIR": str(tmp / "data"), "PERMISSIONS_PATH": str(tmp / "permissions.json"),
           "PYTHON_BIN": sys.executable, "NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1"}
    for k in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy", "ALL_PROXY", "all_proxy"): env.pop(k, None)
    log = open(tmp / "bot.log", "w")
    bot = subprocess.Popen([str(ROOT / "target/debug/ticket-bot")], cwd=ROOT, env=env, stdout=log, stderr=log)
    try:
        await scenario(tmp / "data")
        print("全部通過")
    finally:
        bot.kill(); bot.wait()
        print("--- bot log ---"); print((tmp / "bot.log").read_text()[-4000:])
        shutil.rmtree(tmp, ignore_errors=True)
        await runner.cleanup()

asyncio.run(main())
