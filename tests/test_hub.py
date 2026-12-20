"""커뮤니티 허브: 설정 · 개설 · 참여 · 시작 · 찾기 · 미션 대상"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

import test_discord_handler as td  # noqa: E402
from channels import hub  # noqa: E402
from channels.discord_bot import VIEW_CHANNEL, is_admin  # noqa: E402
from core.commands import handle_command  # noqa: E402
from core.tenancy import study_groups  # noqa: E402
from fakes import FakeBot, HubRepoFake  # noqa: E402

G, BOT_ID = "G1", "APP"


def setup():
    repo, bot = HubRepoFake(), FakeBot()
    cfg, created = hub.setup_hub(bot, repo, G, BOT_ID)
    return repo, bot, cfg, created


def test_setup_creates_layered_layout_and_is_idempotent():
    repo, bot, cfg, added = setup()
    names = [c[1]["name"] for c in bot.of("create_channel")]
    assert names == ["📌 안내", "📢-공지", "📜-규칙", "🚀-시작하기", "💬 커뮤니티", "💬-자유수다", "🙋-질문답변",
                     "📰-취업정보", "🎉-합격후기", "🏆-랭킹", "🧭 직군 라운지", "💻-개발-라운지", "📚 스터디",
                     "📋-스터디-모집", "✅-인증", "🗂️ 내 공간", "🗂️-내-미션"]
    assert [r[1]["name"] for r in bot.of("create_role")][0] == "작심러" and len(bot.of("create_role")) == 6
    by = {c[1]["name"]: c[1] for c in bot.of("create_channel")}
    member, dev = cfg["roles"]["member"], cfg["roles"]["family:dev"]

    def rule(ch, rid):
        return next((o for o in by[ch]["overwrites"] if o["id"] == rid), None)
    from channels.discord_bot import SEND_MESSAGES, VIEW_CHANNEL
    assert int(rule("🚀-시작하기", G)["allow"]) & VIEW_CHANNEL                  # 모두 봄
    assert int(rule("💬-자유수다", G)["deny"]) & VIEW_CHANNEL                    # 방문자는 못 봄
    assert int(rule("💬-자유수다", member)["allow"]) & SEND_MESSAGES              # @작심러는 대화
    assert rule("💻-개발-라운지", member) is None and int(rule("💻-개발-라운지", dev)["allow"]) & VIEW_CHANNEL
    assert int(rule("📋-스터디-모집", member)["deny"]) & SEND_MESSAGES           # 모집글은 봇만
    assert int(rule("🗂️-내-미션", member)["deny"]) & SEND_MESSAGES
    forum = by["📋-스터디-모집"]
    assert len(forum["available_tags"]) <= 20  # 디스코드 포럼 태그 한도
    assert all(cfg["recruitTags"].values()) and all(cfg["verifyTags"].values())
    assert cfg["lounges"]["dev"] and cfg["loungeTags"]["dev"]["기술블로그"] and cfg["myWebhook"]
    hub_msg = [c for c in bot.of("send") if c[1] == cfg["startChannelId"]][0][2]
    assert [b["custom_id"] for b in hub_msg["components"][0]["components"]] == \
        ["hub:start", "hub:find", "hub:create", "hub:verify"]
    _, again = hub.setup_hub(bot, repo, G, BOT_ID)
    assert again == [] and len(bot.of("create_channel")) == 17


def test_old_layout_is_upgraded_in_place():
    repo, bot = HubRepoFake(), FakeBot()
    repo.cfg[G] = {"categoryId": "OLDCAT", "startChannelId": "START", "recruitForumId": "REC", "verifyForumId": "VER",
                   "recruitTags": {"family:dev": "t"}, "verifyTags": {"wake": "t"}, "familyCategories": {}}
    cfg, added = hub.setup_hub(bot, repo, G, BOT_ID)
    edits = {c[1]: c[2] for c in bot.of("edit_channel")}
    assert edits["START"]["parent_id"] == cfg["infoCategoryId"] and edits["OLDCAT"]["name"] == "📚 스터디"
    assert "REC" in edits and "VER" in edits
    assert "📋-스터디-모집" not in [c[1]["name"] for c in bot.of("create_channel")]  # 기존 포럼은 그대로 쓴다
    assert cfg["startChannelId"] == "START" and cfg["layout"] == 2


def test_welcome_member_gives_roles_and_private_room():
    repo, bot, cfg, _ = setup()
    uid = repo.ensure_user("d1")
    repo.set_job(uid, "backend")
    out = hub.welcome_member(bot, repo, cfg, G, "d1", "현준")
    assert out == {"ok": True, "room": out["room"], "new_room": True}
    assert ("add_role", "d1", cfg["roles"]["member"]) in bot.calls
    assert ("add_role", "d1", cfg["roles"]["family:dev"]) in bot.calls
    t = bot.of("thread")[0][1]
    assert t["parent_id"] == cfg["myChannelId"] and t["name"] == "🗂️ 현준의 미션방"
    assert ("thread_member", t["id"], "d1") in bot.calls
    assert repo.users[uid]["myRoomUrl"] == f"{cfg['myWebhook']}#thread={t['id']}"
    again = hub.welcome_member(bot, repo, cfg, G, "d1", "현준")
    assert again["new_room"] is False and len(bot.of("thread")) == 1
    repo.set_job(uid, "pm")
    hub.welcome_member(bot, repo, cfg, G, "d1", "현준")
    assert ("remove_role", "d1", cfg["roles"]["family:dev"]) in bot.calls  # 직군을 바꾸면 예전 직군 역할을 뺀다
    nojob = repo.ensure_user("d9")
    assert hub.welcome_member(bot, repo, cfg, G, "d9", "x")["ok"] is False and nojob


def test_room_is_personal_target_and_study_wins():
    from core.tenancy import study_groups, webhook_for
    repo, bot, cfg, _ = setup()
    uid = repo.ensure_user("d1")
    repo.set_job(uid, "backend")
    repo.set_home_guild(uid, G)
    hub.welcome_member(bot, repo, cfg, G, "d1", "현준")
    room = repo.users[uid]["myRoomUrl"]
    assert [g["webhook"] for g in study_groups(repo, "https://default")] == [room]
    repo.users[uid]["solo"] = True
    assert webhook_for(repo, repo.get_profile(uid), "https://default") == "dm:d1"  # DM으로 받기가 우선
    repo.users[uid]["solo"] = False
    assert webhook_for(repo, repo.get_profile(uid), "https://default") == room


def test_ranking_message():
    msg = hub.ranking_message([{"discordId": "1", "points": 40, "streak": 3}, {"discordId": "2", "points": 0},
                               {"discordId": "3", "points": 120, "streak": 9}], "12/21 주간")
    assert msg["content"].index("<@3>") < msg["content"].index("<@1>") and "<@2>" not in msg["content"]
    assert hub.ranking_message([], "x") is None


def test_recruit_join_until_full_starts_private_channel():
    repo, bot, cfg, _ = setup()
    owner = repo.ensure_user("d1")
    study = hub.create_recruit(bot, repo, cfg, G, owner, {"name": "백엔드 면접", "job": "backend",
                                                          "kind": "interview", "capacity": 3})
    post = bot.of("post")[0]
    assert post[1] == cfg["recruitForumId"] and post[2] == "[백엔드·면접] 백엔드 면접"
    assert set(post[4]) == {cfg["recruitTags"][k] for k in ("family:dev", "kind:interview", "status:recruiting")}
    assert "1/3명" in post[3]["content"]

    u2, u3 = repo.ensure_user("d2"), repo.ensure_user("d3")
    out = hub.join(bot, repo, cfg, study["studyId"], u2, BOT_ID)
    assert "참여했어요" in out and "2/3명" in bot.of("edit_message")[-1][3]["content"]
    assert hub.join(bot, repo, cfg, study["studyId"], u2, BOT_ID) == "이미 참여한 스터디예요."
    out = hub.join(bot, repo, cfg, study["studyId"], u3, BOT_ID)  # 3명 -> 자동 시작
    assert "시작했어요" in out
    s = repo.get_study(study["studyId"])
    assert s["status"] == "active" and s["webhookUrl"].startswith("https://discord.com/api/webhooks/")
    ch = [c[1] for c in bot.of("create_channel") if c[1]["type"] == 0][-1]
    assert ch["parent_id"] == repo.cfg[G]["familyCategories"]["dev"]  # 💻 개발 스터디 카테고리
    deny_everyone = next(o for o in ch["overwrites"] if o["id"] == G)
    assert int(deny_everyone["deny"]) & VIEW_CHANNEL  # 비공개
    assert {o["id"] for o in ch["overwrites"] if o["type"] == 1} == {BOT_ID, "d1", "d2", "d3"}
    assert all(repo.users[u]["primaryStudyId"] == s["studyId"] for u in (owner, u2, u3))
    assert repo.list_recruiting(G, "dev") == []
    assert bot.of("edit_channel")[-1][2]["applied_tags"][-1] == cfg["recruitTags"]["status:active"]
    assert hub.join(bot, repo, cfg, study["studyId"], repo.ensure_user("d4"), BOT_ID) == "모집이 끝난 스터디예요."


def test_only_owner_can_start():
    repo, bot, cfg, _ = setup()
    owner, other = repo.ensure_user("d1"), repo.ensure_user("d2")
    study = hub.create_recruit(bot, repo, cfg, G, owner, {"name": "s", "job": "marketing", "kind": "resume", "capacity": 5})
    assert hub.start(bot, repo, cfg, study["studyId"], other, BOT_ID) == (False, "스터디 시작은 개설자만 할 수 있어요.")
    ok, msg = hub.start(bot, repo, cfg, study["studyId"], owner, BOT_ID)
    assert ok and repo.cfg[G]["familyCategories"]["biz"]


def test_find_lists_family_studies():
    repo, bot, cfg, _ = setup()
    u = repo.ensure_user("d1")
    hub.create_recruit(bot, repo, cfg, G, u, {"name": "프론트 코테", "job": "frontend", "kind": "coding", "capacity": 4})
    hub.create_recruit(bot, repo, cfg, G, u, {"name": "마케팅 자소서", "job": "marketing", "kind": "resume", "capacity": 4})
    msg = hub.find_message(repo, G, "dev", u)
    assert "프론트 코테" in msg["content"] and "마케팅" not in msg["content"] and msg["flags"] == 64
    assert msg["components"][1]["components"][0]["custom_id"].startswith("hub:join:")


def test_study_groups_hub_rules():
    repo, bot, cfg, _ = setup()
    a, b = repo.ensure_user("d1"), repo.ensure_user("d2")
    repo.set_home_guild(a, G)
    repo.set_home_guild(b, "OTHER")
    study = hub.create_recruit(bot, repo, cfg, G, a, {"name": "s", "job": "backend", "kind": "cs", "capacity": 9})
    # 모집 중: 허브 사용자 a는 미션 없음, 허브 밖 b는 기본 채널
    groups = study_groups(repo, "https://default")
    assert [[p["userId"] for p in g["profiles"]] for g in groups] == [[b]] and groups[0]["webhook"] == "https://default"
    hub.start(bot, repo, cfg, study["studyId"], a, BOT_ID)
    groups = study_groups(repo, "https://default")
    by = {g["webhook"]: [p["userId"] for p in g["profiles"]] for g in groups}
    assert by[repo.get_study(study["studyId"])["webhookUrl"]] == [a] and by["https://default"] == [b]


def test_register_in_hub_does_not_create_guild_study():
    repo, bot, cfg, _ = setup()

    class Solved:
        def lookup_user(self, h):
            return {"handle": h, "level": 13}

    def save_profile(discord_id, boj, handle, lvl, src):
        uid = repo.ensure_user(discord_id)
        repo.users[uid].update(bojHandle=boj, baseLevel=lvl)
        return uid, True
    repo.save_profile = save_profile
    repo.join_study_for_guild = lambda *a: (_ for _ in ()).throw(AssertionError("허브에서는 호출되면 안 됨"))
    out = handle_command("등록", "d9", {"백준아이디": "hj"}, repo, Solved(), guild_id=G)
    assert "스터디 찾기" in out and repo.users[repo.links["d9"]]["homeGuildId"] == G


def test_admin_check_and_setup_command_permission(monkeypatch):
    assert is_admin(str(1 << 3)) and is_admin(str(1 << 5)) and not is_admin("0") and not is_admin(None)
    payload = {"type": 2, "application_id": "app", "token": "t", "guild_id": G,
               "member": {"user": {"id": "42"}, "permissions": "0"}, "data": {"name": "허브설정"}}
    body = json.loads(td.handler_module.handler(td._event(payload), td._Ctx())["body"])
    assert body["type"] == 4 and "관리자" in body["data"]["content"]
    calls = []
    monkeypatch.setattr(td.handler_module, "_invoke_async", lambda fn, p: calls.append(p))
    payload["member"]["permissions"] = str(1 << 3)
    body = json.loads(td.handler_module.handler(td._event(payload), td._Ctx())["body"])
    assert body["type"] == 5 and calls[0]["deferred"]["name"] == "hub_setup"


def test_hub_buttons_route(monkeypatch):
    repo = HubRepoFake()
    monkeypatch.setattr(td.handler_module, "_deps", {"repo": repo, "solvedac": None, "notion": None})
    calls = []
    monkeypatch.setattr(td.handler_module, "_invoke_async", lambda fn, p: calls.append(p))

    def click(cid, values=None):
        payload = {"type": 3, "application_id": "app", "token": "t", "guild_id": G,
                   "member": {"user": {"id": "42"}}, "data": {"custom_id": cid, "values": values or []}}
        return json.loads(td.handler_module.handler(td._event(payload), td._Ctx())["body"])

    assert "직무" in click("hub:create")["data"]["content"]  # 직무 전에는 개설 불가
    uid = repo.ensure_user("42")
    repo.set_job(uid, "backend")
    menu = click("hub:create")
    assert menu["data"]["components"][0]["components"][0]["custom_id"] == "hub:kind:backend"
    modal = click("hub:kind:backend", ["interview"])
    assert modal["type"] == 9 and modal["data"]["custom_id"] == "hub:new:backend:interview"
    assert click("hub:join:s1")["type"] == 5 and calls[-1]["deferred"]["name"] == "hub_join"
    assert click("hub:find")["data"]["flags"] == 64


def test_bot_client_multipart_forum_post(monkeypatch):
    from channels import discord_bot
    sent = {}

    class Res:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return b'{"id": "T1"}'

    def fake_urlopen(req, timeout):
        sent.update(url=req.full_url, ct=req.headers["Content-type"], data=req.data, auth=req.headers["Authorization"])
        return Res()
    monkeypatch.setattr(discord_bot.urllib.request, "urlopen", fake_urlopen)
    bot = discord_bot.BotClient(token="tok")
    out = bot.start_forum_post("F1", "⏰ 기상", {"content": "hi"}, ["t1"], file=("proof.jpeg", b"\xff\xd8img", "image/jpeg"))
    assert out["id"] == "T1" and sent["url"].endswith("/channels/F1/threads") and sent["auth"] == "Bot tok"
    assert sent["ct"].startswith("multipart/form-data") and b'"applied_tags": ["t1"]' in sent["data"]
    assert b'name="files[0]"; filename="proof.jpeg"' in sent["data"] and b'"attachments": [{"id": 0' in sent["data"]
