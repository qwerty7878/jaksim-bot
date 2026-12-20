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


def test_view_job_first_and_boj_only_for_algorithm_jobs():
    v = onboarding_view(None)
    assert [s["id"] for s in v["steps"]] == ["job", "apply"] and not v["ready"]
    msg = onboarding_message(v)
    assert msg["components"][0]["components"][0]["custom_id"] == "onb:family" and msg["flags"] == 64

    dev = onboarding_view({"userId": "u1", "job": "backend"})
    assert [s["id"] for s in dev["steps"]] == ["job", "boj", "github", "apply"] and not dev["ready"]
    assert [j["value"] for j in dev["jobs"]][:2] == ["backend", "frontend"]

    mkt = onboarding_view({"userId": "u1", "job": "marketing"})
    assert [s["id"] for s in mkt["steps"]] == ["job", "apply"] and mkt["ready"]  # 마케팅은 백준 없이 바로 준비 완료
    ids = [c["custom_id"] for row in onboarding_message(mkt)["components"] for c in row["components"]]
    assert "onb:boj" not in ids and "onb:github" not in ids and "onb:job" in ids

    legacy = onboarding_view({"userId": "u1", "goal": "frontend", "bojHandle": "hj", "baseLevel": 13})
    assert legacy["job"] == "frontend" and legacy["ready"]  # 예전 '목표' 값도 직무로 읽는다


def _component(custom_id, values=None, monkeypatch=None, repo=None):
    monkeypatch.setattr(H, "_deps", {"repo": repo, "solvedac": None, "notion": None})
    payload = {"type": 3, "application_id": "app", "token": "tok",
               "member": {"user": {"id": "42"}}, "data": {"custom_id": custom_id, "values": values or []}}
    res = H.handler(td._event(payload), td._Ctx())
    return json.loads(res["body"])


def test_buttons_family_job_and_guides(monkeypatch):
    from fakes import HubRepoFake
    repo = HubRepoFake()
    body = _component("onb:family", ["biz"], monkeypatch, repo)
    assert body["type"] == 7 and "onb:job" in json.dumps(body["data"]["components"])
    body = _component("onb:job", ["marketing"], monkeypatch, repo)
    uid = repo.links["42"]
    assert body["type"] == 7 and repo.users[uid]["job"] == "marketing" and "마케팅" in body["data"]["content"]
    body = _component("onb:boj", monkeypatch=monkeypatch, repo=repo)
    assert body["type"] == 9 and body["data"]["custom_id"] == "onb:boj"

    body = _component("onb:github", monkeypatch=monkeypatch, repo=Repo({"userId": "u1"}))
    assert body["type"] == 4 and body["data"]["flags"] == 64 and "/깃허브" in body["data"]["content"]


def test_start_command_is_immediate(monkeypatch):
    monkeypatch.setattr(H, "_deps", {"repo": Repo(None), "solvedac": None, "notion": None})
    payload = {"type": 2, "application_id": "app", "token": "tok", "member": {"user": {"id": "42"}},
               "data": {"name": "시작", "options": []}}
    body = json.loads(H.handler(td._event(payload), td._Ctx())["body"])
    assert body["type"] == 4 and "직무" in body["data"]["content"]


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
