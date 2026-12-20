"""/시작 체크리스트 · 목표 팩 · 깃허브 없이 solved.ac 확인"""
import datetime as dt
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

import test_discord_handler as td  # noqa: E402
from channels.discord import onboarding_message  # noqa: E402
from core.commands import handle_command  # noqa: E402
from core.onboarding import onboarding_view  # noqa: E402
from core.verify import refresh_solved  # noqa: E402
from fakes import TenancyFake  # noqa: E402

H = td.handler_module
D = dt.date(2026, 12, 21)


class Repo(TenancyFake):
    def __init__(self, profile=None, mission=None):
        self.profile, self.mission, self.goal = profile, mission, None

    def find_user_id_by_discord(self, d):
        return "u1" if self.profile else None

    def get_profile(self, uid):
        return self.profile

    def set_goal(self, uid, goal):
        self.profile["goal"] = goal

    def get_mission(self, uid, day):
        return self.mission

    def update_mission_items(self, uid, day, items):
        self.mission["items"] = items


def test_view_steps_and_buttons():
    v = onboarding_view(None)
    assert not v["ready"] and [s["done"] for s in v["steps"]] == [False, False, False, False]
    msg = onboarding_message(v)
    ids = [c["custom_id"] for row in msg["components"] for c in row["components"]]
    assert ids == ["onb:boj", "onb:refresh"] and msg["flags"] == 64  # 등록 전에는 목표·연동 버튼 없음

    v = onboarding_view({"bojHandle": "hj", "baseLevel": 13, "goal": "frontend"})
    assert v["ready"] and "프론트엔드" in v["steps"][1]["detail"]
    msg = onboarding_message(v)
    select = msg["components"][1]["components"][0]
    assert select["type"] == 3 and [o["value"] for o in select["options"] if o["default"]] == ["frontend"]
    assert "준비 완료" in msg["content"]


def _component(custom_id, values=None, monkeypatch=None, repo=None):
    monkeypatch.setattr(H, "_deps", {"repo": repo, "solvedac": None, "notion": None})
    payload = {"type": 3, "application_id": "app", "token": "tok",
               "member": {"user": {"id": "42"}}, "data": {"custom_id": custom_id, "values": values or []}}
    res = H.handler(td._event(payload), td._Ctx())
    return json.loads(res["body"])


def test_buttons_modal_goal_and_guides(monkeypatch):
    repo = Repo({"userId": "u1", "bojHandle": "hj", "baseLevel": 13})
    body = _component("onb:boj", monkeypatch=monkeypatch, repo=repo)
    assert body["type"] == 9 and body["data"]["custom_id"] == "onb:boj"

    body = _component("onb:goal", ["frontend"], monkeypatch, repo)
    assert body["type"] == 7 and repo.profile["goal"] == "frontend" and "프론트엔드" in body["data"]["content"]

    body = _component("onb:github", monkeypatch=monkeypatch, repo=repo)
    assert body["type"] == 4 and body["data"]["flags"] == 64 and "/깃허브" in body["data"]["content"]


def test_start_command_is_immediate(monkeypatch):
    monkeypatch.setattr(H, "_deps", {"repo": Repo(None), "solvedac": None, "notion": None})
    payload = {"type": 2, "application_id": "app", "token": "tok", "member": {"user": {"id": "42"}},
               "data": {"name": "시작", "options": []}}
    body = json.loads(H.handler(td._event(payload), td._Ctx())["body"])
    assert body["type"] == 4 and "백준 아이디" in body["data"]["content"]


def test_boj_modal_is_deferred_and_edits_checklist(monkeypatch):
    calls, edits = [], []
    monkeypatch.setattr(H, "_invoke_async", lambda fn, p: calls.append(p))
    payload = {"type": 5, "application_id": "app", "token": "tok", "guild_id": "G1",
               "member": {"user": {"id": "42"}}, "data": {"custom_id": "onb:boj", "components": [
                   {"components": [{"custom_id": "boj", "value": " hj "}]},
                   {"components": [{"custom_id": "tier", "value": ""}]}]}}
    body = json.loads(H.handler(td._event(payload), td._Ctx())["body"])
    job = calls[0]["deferred"]
    assert body["type"] == 6 and job["name"] == "onboard_boj" and job["options"] == {"백준아이디": "hj"}
    assert job["guild_id"] == "G1"

    class Solved:
        def lookup_user(self, h):
            return {"handle": h, "level": 13}

    class R(Repo):
        def save_profile(self, *a):
            self.profile = {"userId": "u1", "bojHandle": "hj", "baseLevel": 13}
            return "u1", True

        def join_study_for_guild(self, g, u):
            return {"studyId": "s"}, "owner", True

    monkeypatch.setattr(H, "_deps", {"repo": R(None), "solvedac": Solved(), "notion": None})
    monkeypatch.setattr(H, "_edit_original", lambda a, t, c: edits.append(c))
    H._run_deferred(job)
    assert "등록 완료" in edits[0]["content"] and edits[0]["components"]


def test_edit_original_drops_flags(monkeypatch):
    sent = {}

    class Res:
        def close(self):
            pass

    monkeypatch.setattr(H.urllib.request, "urlopen", lambda req, timeout: sent.update(body=req.data) or Res())
    H._edit_original("a", "t", {"content": "x", "flags": 64, "components": []})
    assert json.loads(sent["body"]) == {"content": "x", "components": []}


class Solved:
    def __init__(self, solved):
        self.solved, self.calls = solved, 0

    def has_solved(self, handle, pid):
        self.calls += 1
        return pid in self.solved


def test_refresh_solved_only_touches_solvedac_items():
    items = [{"type": "algorithm", "id": 1, "verifier": "solvedac", "status": "todo"},
             {"type": "algorithm", "id": 2, "verifier": "solvedac", "status": "todo"},
             {"type": "algorithm", "id": 3, "verifier": "github_commit", "status": "todo"},
             {"type": "interview", "id": 9, "status": "todo"}]
    client = Solved({1, 3})
    assert refresh_solved(client, {"bojHandle": "hj"}, items, "t") == 1
    assert [i["status"] for i in items] == ["done", "todo", "todo", "todo"] and client.calls == 2


def test_check_command(monkeypatch):
    from core import mission as m
    monkeypatch.setattr(m, "today_kst", lambda: D)
    items = [{"type": "algorithm", "id": 1, "verifier": "solvedac", "status": "todo"},
             {"type": "algorithm", "id": 2, "verifier": "solvedac", "status": "todo"}]
    repo = Repo({"userId": "u1", "bojHandle": "hj"}, {"items": items})
    out = handle_command("확인", "42", {}, repo, solvedac=Solved({2}))
    assert "새로 1개" in out and "**1/2**" in out
    assert "아직 없어요" in handle_command("확인", "42", {}, Repo({"userId": "u1"}), solvedac=Solved(set()))
