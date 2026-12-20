"""개인 설정 · 기본 습관 · 자격증 디데이 · 혼자 하기(DM)"""
import datetime as dt
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

import test_discord_handler as td  # noqa: E402
from core import certs, interview  # noqa: E402
from core.commands import handle_command  # noqa: E402
from core.mission import build_mission, mission_view  # noqa: E402
from core.recommend import pick_sqls  # noqa: E402
from core.settings import effective, merge  # noqa: E402
from core.tenancy import study_groups, webhook_for  # noqa: E402
from fakes import HubRepoFake  # noqa: E402

D = dt.date(2026, 12, 21)
H = td.handler_module


class Solved:
    def __init__(self):
        self.n = 0

    def random_problem(self, q):
        self.n += 1
        return {"id": self.n, "title": f"p{self.n}", "level": 8}


def test_effective_defaults_overrides_and_study_minimums():
    e = effective({"job": "backend"})
    assert e["counts"] == {"algo": 3, "sql": 1, "personality": 1, "cs_basic": 1, "cs_advanced": 1, "job": 0}
    assert e["habits"] == ["wake", "apply", "exercise", "scrap"] and e["wakeTime"] == "09:00"
    mine = {"job": "backend", "settings": {"counts": {"algo": 0, "sql": 9}, "habits": ["exercise"], "wakeTime": "07:30"}}
    e = effective(mine)
    assert e["counts"]["algo"] == 0 and e["counts"]["sql"] == 3 and e["habits"] == ["exercise"] and e["wakeTime"] == "07:30"
    e = effective(mine, {"kind": "coding", "status": "active"})
    assert e["counts"]["algo"] == 2 and e["minimums"] == {"algo": 2}  # 코테 스터디 최소 2
    e = effective(mine, {"kind": "routine", "status": "active"})
    assert e["habits"] == ["wake", "apply", "exercise"]
    e = effective({"job": "marketing", "settings": {"counts": {"personality": 0}}}, {"kind": "interview", "status": "active"})
    assert e["counts"]["personality"] == 1 and e["counts"]["job"] == 1
    assert effective(mine, {"kind": "coding", "status": "recruiting"})["counts"]["algo"] == 0  # 진행 중일 때만
    assert merge({"counts": {"algo": 2}, "habits": ["wake"]}, counts={"sql": 0}) == \
        {"counts": {"algo": 2, "sql": 0}, "habits": ["wake"]}


def test_counts_change_mission_size():
    profile = {"job": "backend", "bojHandle": "hj", "baseLevel": 10, "githubRepo": "a/b",
               "settings": {"counts": {"algo": 5, "sql": 2, "cs_basic": 2}, "habits": []}}
    sql = [{"id": i, "title": f"s{i}"} for i in range(10)]
    qs = interview.todays_questions(D, None, (), None, effective(profile)["counts"])
    items = build_mission(Solved(), profile, D, sql, qs)
    types = [i["type"] for i in items]
    assert types.count("algorithm") == 5 and types.count("sql") == 2
    assert [i["label"] for i in items if i["type"] == "algorithm"] == ["쉬움", "적당", "도전", "쉬움", "적당"]
    cs = [i for i in items if i.get("track") == "cs_basic"]
    assert len(cs) == 2 and cs[0]["id"] != cs[1]["id"]
    assert pick_sqls(sql, D, 2) != pick_sqls(sql, D + dt.timedelta(days=1), 2)


def test_find_item_walks_through_same_track():
    m = {"items": [{"type": "interview", "track": "cs_basic", "id": 1, "status": "done"},
                   {"type": "interview", "track": "cs_basic", "id": 2, "status": "todo"}]}
    assert interview.find_item(m, "cs_basic")["id"] == 2


def test_certs_custom_notes_and_mission_items():
    c = certs.upsert([], certs.custom("정보보안기사", D + dt.timedelta(days=10), D + dt.timedelta(days=1)))
    assert certs.notes(c, D) == ["📜 🗓️ 정보보안기사 접수 내일 시작"]
    assert certs.notes(c, D + dt.timedelta(days=2)) == ["📜 정보보안기사 시험 D-8"]
    items = certs.mission_items(c, D)
    assert items[0]["title"] == "정보보안기사 시험 공부" and items[0]["dday"] == 10
    assert certs.mission_items(c, D - dt.timedelta(days=10)) == []  # 20일 전은 아직
    assert certs.notes(c, D + dt.timedelta(days=10)) == ["📜 ⚠️ 정보보안기사 시험 오늘"]
    assert "📜 D-10" in mission_view("1", D, items)["rows"][0]["meta"]
    old = [{"name": "ADsP", "examDate": "2027-01-10"}]  # 예전에 저장한 모양도 읽는다
    assert certs.notes(old, D) == ["📜 ADsP 시험 D-20"]


def test_gisa_preset_walks_through_reg_exam_result():
    from core import certdata
    sch = certdata.schedule("정보처리기사", None, D)
    assert sch["name"] == "정보처리기사 2027 1회" and [e["label"] for e in sch["events"]] == \
        ["필기 접수", "필기 시험", "필기 발표", "실기 접수", "실기 시험", "최종 발표"]
    c = [{"name": sch["name"], "events": sch["events"], "site": sch["site"]}]
    assert certs.notes(c, D) == ["📜 정보처리기사 2027 1회 필기 접수 D-28"]
    assert certs.notes(c, dt.date(2027, 1, 17)) == ["📜 🗓️ 정보처리기사 2027 1회 필기 접수 내일 시작"]
    assert certs.notes(c, dt.date(2027, 1, 21)) == ["📜 ⏰ 정보처리기사 2027 1회 필기 접수 오늘 마감"]
    assert certs.notes(c, dt.date(2027, 2, 20)) == ["📜 정보처리기사 2027 1회 필기 시험 진행 중"]
    assert certs.notes(c, dt.date(2027, 3, 10)) == ["📜 🎉 정보처리기사 2027 1회 필기 발표 오늘"]
    # CBT 기간 안의 내 시험일로 디데이를 맞추면 공부 미션도 그 날 기준
    assert certs.set_my_exam_date(c[0], dt.date(2027, 2, 20))
    assert certs.mission_items(c, dt.date(2027, 2, 10))[0]["dday"] == 10
    assert certs.notes(c, dt.date(2027, 2, 20)) == ["📜 ⚠️ 정보처리기사 2027 1회 필기 시험 오늘"]
    assert certdata.schedule("정보처리기사", None, dt.date(2027, 1, 22))["round"] == 2  # 1회 접수가 끝나면 2회
    assert certdata.schedule("정보처리기사", 3, D, practical_only=True)["events"][0]["label"] == "실기 접수"
    assert certdata.schedule("한능검 기본", 82, D) is None  # 82회는 심화만
    h = certdata.schedule("한능검 심화", None, D)
    assert h["name"] == "한국사능력검정 심화 82회" and h["events"][1]["start"] == "2027-02-13"
    assert certdata.schedule("정보처리기사", None, dt.date(2027, 8, 1)) is None  # 올해 회차가 다 지남


def test_cert_command():
    repo = HubRepoFake()
    assert "등록한 자격증이 없어요" in handle_command("자격증", "42", {}, repo)
    assert "형식" in handle_command("자격증", "42", {"이름": "ADsP", "시험일": "내일"}, repo)
    out = handle_command("자격증", "42", {"이름": "ADsP", "시험일": "2099-03-01", "발표일": "2099-03-20"}, repo)
    assert "저장했어요" in out and "발표 3.20" in out
    assert "지웠어요" in handle_command("자격증", "42", {"이름": "ADsP", "삭제": True}, repo)
    out = handle_command("자격증", "42", {"종목": "정보처리기사", "회차": 1}, repo)
    assert "정보처리기사 2027 1회" in out and "q-net" in out
    uid = repo.links["42"]
    assert len(repo.users[uid]["certs"][0]["events"]) == 6
    out = handle_command("자격증", "42", {"이름": "정보처리기사 2027 1회", "시험일": "2027-02-20"}, repo)
    assert "내 시험일" in out and repo.users[uid]["certs"][0]["events"][1]["mine"] == "2027-02-20"
    assert "시험 기간 밖" in handle_command("자격증", "42", {"이름": "정보처리기사 2027 1회", "시험일": "2027-04-01"}, repo)
    assert "가능한 회차" in handle_command("자격증", "42", {"종목": "한능검 기본", "회차": 82}, repo)


def test_proof_marks_habit_and_cert_items():
    repo = HubRepoFake()
    uid = repo.ensure_user("42")
    repo.missions[(uid, D)] = {"items": [{"type": "habit", "kind": "exercise", "status": "todo"},
                                         {"type": "cert", "status": "todo"}]}
    assert H.mark_proof_done(repo, uid, D, "exercise", "t")
    assert H.mark_proof_done(repo, uid, D, "cert", "t")
    assert not H.mark_proof_done(repo, uid, D, "wake", "t")
    assert [i["status"] for i in repo.missions[(uid, D)]["items"]] == ["done", "done"]


def test_apply_habit_done_from_notion_submission():
    from core import applications as ap
    from test_applications import page
    apps = [ap.parse_page(page("p1", "토스", submitted=True, created="2026-12-21T02:00:00.000Z"))]
    items = [{"type": "habit", "kind": "apply", "status": "todo"}]
    assert ap.refresh_items(items, apps, D, "t") == 1 and items[0]["status"] == "done"


def test_solo_users_get_dm_group_and_study_wins():
    repo = HubRepoFake()
    a, b = repo.ensure_user("d1"), repo.ensure_user("d2")
    repo.users[a]["solo"] = True
    repo.set_home_guild(b, "HUB")
    repo.cfg["HUB"] = {"startChannelId": "C"}
    groups = study_groups(repo, "https://default")
    assert [(g["webhook"], [p["userId"] for p in g["profiles"]]) for g in groups] == [("dm:d1", [a])]
    assert webhook_for(repo, repo.get_profile(a), "https://default") == "dm:d1"
    sid = repo.create_hub_study("HUB", a, {"name": "s", "job": "backend", "family": "dev", "kind": "cs"})["studyId"]
    repo.update_study(sid, status="active", webhookUrl="https://study")
    repo.set_primary_study(a, sid)
    assert webhook_for(repo, repo.get_profile(a), "https://default") == "https://study"  # 스터디 참여 후에는 채널로


def test_dm_post_and_edit_use_bot(monkeypatch):
    from channels import discord, discord_bot
    calls = []

    class Bot:
        def __init__(self, token=None):
            pass

        def dm_channel(self, uid):
            calls.append(("dm", uid))
            return "DM1"

        def _req(self, method, path, body=None, files=None):
            calls.append((method, path, bool(files)))
            return {"id": "M1"}

        def edit_message(self, ch, mid, payload):
            calls.append(("edit", ch, mid))
    monkeypatch.setattr(discord_bot, "BotClient", Bot)
    assert discord.post("dm:42", {"content": "hi", "_file": {"name": "a.py", "content": "x"}}) == "M1"
    discord.edit("dm:42", "M1", {"content": "x"})
    assert calls == [("dm", "42"), ("POST", "/channels/DM1/messages", True), ("dm", "42"), ("edit", "DM1", "M1")]


def _click(monkeypatch, repo, cid, values=None):
    monkeypatch.setattr(H, "_deps", {"repo": repo, "solvedac": None, "notion": None})
    payload = {"type": 3, "application_id": "app", "token": "t", "member": {"user": {"id": "42"}},
               "data": {"custom_id": cid, "values": values or []}}
    return json.loads(H.handler(td._event(payload), td._Ctx())["body"])


def test_settings_panel_flow(monkeypatch):
    repo = HubRepoFake()
    monkeypatch.setattr(H, "_deps", {"repo": repo, "solvedac": None, "notion": None})
    body = json.loads(H.handler(td._event({"type": 2, "application_id": "app", "token": "t",
                                           "member": {"user": {"id": "42"}}, "data": {"name": "설정"}}),
                                td._Ctx())["body"])
    assert body["type"] == 4 and "내 미션 설정" in body["data"]["content"] and body["data"]["flags"] == 64
    uid = repo.links["42"]
    body = _click(monkeypatch, repo, "set:algo", ["5"])
    assert body["type"] == 7 and repo.users[uid]["settings"]["counts"]["algo"] == 5
    _click(monkeypatch, repo, "set:habits", ["wake", "scrap"])
    assert repo.users[uid]["settings"]["habits"] == ["wake", "scrap"]
    assert _click(monkeypatch, repo, "set:more")["type"] == 9
    body = _click(monkeypatch, repo, "set:solo")
    assert repo.users[uid]["solo"] is True and "DM" in body["data"]["content"]
    modal = {"type": 5, "application_id": "app", "token": "t", "member": {"user": {"id": "42"}},
             "data": {"custom_id": "set:numbers", "components": [
                 {"components": [{"custom_id": "personality", "value": "2"}]},
                 {"components": [{"custom_id": "cs_basic", "value": "9"}]},
                 {"components": [{"custom_id": "cs_advanced", "value": "0"}]},
                 {"components": [{"custom_id": "job", "value": "1"}]},
                 {"components": [{"custom_id": "wake", "value": "7:05"}]}]}}
    body = json.loads(H.handler(td._event(modal), td._Ctx())["body"])
    s = repo.users[uid]["settings"]
    assert s["counts"]["personality"] == 2 and "cs_basic" not in s["counts"] and s["wakeTime"] == "07:05"
    assert "범위를 벗어난" in body["data"]["content"]


def test_wake_deadline_uses_settings(monkeypatch):
    from core import mission, proof
    repo = HubRepoFake()
    uid = repo.ensure_user("42")
    repo.users[uid]["settings"] = {"wakeTime": "07:00"}
    monkeypatch.setattr(mission, "today_kst", lambda: D)
    vision = lambda p, img, mime, spec: {"ok": "yes", "time_seen": "08:00", "reason": "시계"}  # noqa: E731
    job = {"discord_id": "42", "guild_id": None, "options": {"종류": "wake"},
           "attachment": {"url": "u", "content_type": "image/png"}}
    out = H.run_proof(job, repo=repo, vision=vision, download=lambda u: (b"i", "image/png"),
                      now=dt.datetime(2026, 12, 21, 8, 2, tzinfo=proof.KST))
    assert "마감(07:00" in out
