"""오늘의 면접 질문 3종 (인성 · CS 기본 · CS 심화) 테스트"""

import datetime as dt
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

import test_discord_handler  # noqa: F401  (서명 키를 먼저 정해야 handler 모듈이 맞게 로드된다)
from test_discord_handler import _event, handler_module as h
from channels.discord import grade_message, interview_modal, message_text, mission_message
from core import interview
from core.mission import build_mission, mission_view

D = interview.START


def rt(text):
    return [{"plain_text": text}]


class FakeNotion:
    def query_all(self, db, body=None):
        return [{"id": "p1", "properties": {"질문": {"type": "title", "title": rt("헬스체크?")},
                                            "번호": {"type": "number", "number": 152},
                                            "카테고리": {"type": "select", "select": {"name": "분산 시스템"}}}}]

    def children(self, block_id):
        if block_id == "p1":
            return [{"id": "c1", "type": "callout", "has_children": True, "callout": {"rich_text": rt("3줄 요약")}},
                    {"id": "t1", "type": "toggle", "toggle": {"rich_text": rt("Q1. liveness와 readiness?")}}]
        if block_id == "c1":
            return [{"type": "numbered_list_item", "numbered_list_item": {"rich_text": rt("핵심1")}}]
        return []


def test_banks_are_well_formed():
    basic, pers = interview.load_bank("cs_basic"), interview.load_bank("personality")
    assert len(basic) >= 100 and len(pers) >= 30
    assert all(q["key"] for q in basic) and all(q["guide"] for q in pers)
    assert len({q["id"] for q in basic}) == len(basic)
    assert basic[0]["category"] != basic[1]["category"]  # 분야를 번갈아 낸다


def test_todays_questions_three_tracks():
    qs = interview.todays_questions(D, interview.load_notion_questions(FakeNotion(), "db"))
    assert [q["track"] for q in qs] == ["personality", "cs_basic", "cs_advanced"]
    assert qs[0]["title"] == interview.load_bank("personality")[0]["title"]
    assert qs[2]["pageId"] == "p1"
    assert [q["track"] for q in interview.todays_questions(D, None)] == ["personality", "cs_basic"]  # 노션 없으면 2개


def test_mission_rows():
    no_algo = type("C", (), {"random_problem": lambda self, q: None})()
    items = build_mission(no_algo, {"bojHandle": "a"}, D, [], interview.todays_questions(D, None))
    msg = message_text(mission_message(mission_view("1", D, items)))
    assert "· 🙋 인성" in msg and "· 📘 CS 기본" in msg
    items[0].update(status="done", score=80)
    assert "· 🙋 인성 · 80점~~" in message_text(mission_message(mission_view("1", D, items)))


from fakes import TenancyFake  # noqa: E402


class Repo(TenancyFake):
    def __init__(self, items):
        self.mission = {"messageId": "m1", "items": items}
        self.updated = None

    def find_user_id_by_discord(self, d):
        return "u1"

    def get_mission(self, uid, day):
        return self.mission

    def update_mission_items(self, uid, day, items):
        self.updated = items

    def get_profile(self, uid):
        return {"discordId": "42", "baseLevel": 13}


def items():
    return [dict(q, type="interview", status="todo") for q in
            interview.todays_questions(D, interview.load_notion_questions(FakeNotion(), "db"))]


ANSWER = "프로세스는 독립된 메모리를 가진 실행 단위이고 스레드는 그 안에서 메모리를 공유하는 실행 흐름입니다."


def test_cs_basic_graded_with_bank_key():
    prompts = []

    def ask(prompt, spec):
        prompts.append(prompt)
        assert spec == interview.GRADE_SPEC
        return {"score": 78, "good": "정확", "missing": ["예시"], "model_answer": "모범", "followup": "꼬리?"}

    repo = Repo(items())
    out = interview.submit_answer("42", "cs_basic", ANSWER, repo, FakeNotion(), ask, D, "t")
    key = interview.load_bank("cs_basic")[0]["key"][0]
    assert out["updated"] and key in prompts[0] and "기본기" in prompts[0]
    assert repo.updated[1]["status"] == "done" and repo.updated[0]["status"] == "todo"
    msg = grade_message(out["view"])
    assert "📘 CS 기본" in msg and "78점" in msg and "통과" in msg


def test_personality_prompt_has_guide_and_no_invention_rule():
    prompts = []
    interview.submit_answer("42", "personality", "저는 " + "문제의 원인을 끝까지 추적하는 개발자입니다. " * 2,
                            Repo(items()), None,
                            lambda p, spec: prompts.append(p) or {"score": 50, "missing": []}, D, "t")
    assert "인성 면접관" in prompts[0] and interview.load_bank("personality")[0]["guide"][0] in prompts[0]
    assert "지어낸 경력" in prompts[0]


def test_cs_advanced_uses_notion_summary_and_followups():
    prompts = []
    interview.submit_answer("42", "cs_advanced", ANSWER, Repo(items()), FakeNotion(),
                            lambda p, spec: prompts.append(p) or {"score": 90}, D, "t")
    assert "핵심1" in prompts[0] and "liveness와 readiness?" in prompts[0] and "심화" in prompts[0]


def test_fail_short_done_and_error_cases():
    repo = Repo(items())
    out = interview.submit_answer("42", "cs_basic", ANSWER, repo, None, lambda p, spec: {"score": 40}, D, "t")
    assert not out["updated"] and "다시 제출" in grade_message(out["view"])
    assert "너무 짧아요" in grade_message(interview.submit_answer("42", "cs_basic", "짧음", repo, None, None, D, "t")["view"])
    done = items(); done[1].update(status="done", score=88)
    assert "이미 통과" in grade_message(interview.submit_answer("42", "cs_basic", ANSWER, Repo(done), None, None, D, "t")["view"])

    def boom(p, spec):
        raise RuntimeError("busy")
    out = interview.submit_answer("42", "cs_basic", ANSWER, Repo(items()), None, boom, D, "t")
    assert not out["updated"] and "응답하지 않아요" in grade_message(out["view"])


def test_modal_shows_full_question_and_limits():
    m = interview_modal("cs_basic", "CS 기본", "가" * 120, 3)
    text, field = m["data"]["components"]
    assert m["data"]["custom_id"] == "interview:cs_basic:3" and len(m["data"]["title"]) <= 45
    assert text["type"] == 10 and "가" * 120 in text["content"]  # 질문 전체가 잘리지 않는다
    inp = field["component"]
    assert field["type"] == 18 and inp["custom_id"] == "answer" and len(inp["placeholder"]) <= 100
    generic = interview_modal("personality", "인성", None)["data"]
    assert generic["custom_id"] == "interview:personality" and "미션 메시지" in generic["components"][0]["content"]


def test_command_opens_modal_and_submit_is_deferred(monkeypatch):
    monkeypatch.setattr(h, "_get_deps", lambda: {"repo": Repo(items())})
    payload = {"type": 2, "application_id": "a", "token": "t", "member": {"user": {"id": "42"}},
               "data": {"name": "면접답변", "options": [{"name": "종류", "value": "personality"}]}}
    res = json.loads(h.handler(_event(payload), None)["body"])
    assert res["type"] == 9 and res["data"]["custom_id"] == "interview:personality"
    assert "1분 자기소개" in res["data"]["components"][0]["content"]

    jobs = []
    monkeypatch.setattr(h, "_invoke_async", lambda fn, p: jobs.append(p))

    class Ctx:
        function_name = "f"
    submit = {"type": 5, "application_id": "a", "token": "t", "member": {"user": {"id": "42"}},
              "data": {"custom_id": "interview:personality", "components": [{"type": 1, "components": [
                  {"type": 4, "custom_id": "answer", "value": ANSWER}]}]}}
    res = json.loads(h.handler(_event(submit), Ctx())["body"])
    job = jobs[0]["deferred"]
    assert res["type"] == 5 and job["name"] == "interview_submit"
    assert job["options"] == {"answer": ANSWER, "track": "personality", "index": None}
    # 새 입력 창 모양(Label 안의 입력)과 버튼에서 온 위치도 읽는다
    submit["data"] = {"custom_id": "interview:personality:0", "components": [
        {"type": 10}, {"type": 18, "component": {"type": 4, "custom_id": "answer", "value": ANSWER}}]}
    h.handler(_event(submit), Ctx())
    assert jobs[1]["deferred"]["options"] == {"answer": ANSWER, "track": "personality", "index": "0"}


def test_interview_stops_when_ai_quota_is_used_up():
    repo = Repo(items())
    repo.ai_limit_override = 0
    called = []
    out = interview.submit_answer("42", "cs_basic", ANSWER, repo, FakeNotion(), lambda *a, **k: called.append(a),
                                  D, "now")
    assert not called and "횟수" in out["view"]["note"] and not out["updated"]



def test_answer_buttons_flow_and_weak_repeat(monkeypatch):
    import datetime as dt
    from core import interview, mission as mission_mod
    from core.interview import retry_items
    from core.mission import mission_view
    from fakes import HubRepoFake
    D = dt.date(2026, 12, 21)
    repo = HubRepoFake()
    uid = repo.ensure_user("42")
    qs = [{"type": "interview", "track": "cs_basic", "id": 1, "title": "프로세스와 스레드의 차이는?", "status": "todo"},
          {"type": "interview", "track": "cs_basic", "id": 2, "title": "TCP와 UDP의 차이는?", "status": "todo"},
          {"type": "habit", "kind": "wake", "title": "기상", "status": "todo"}]
    repo.missions[(uid, D)] = {"items": qs}
    v = mission_view("42", D, qs)
    msg = mission_message(v)
    job_box = msg["components"][2]  # 진행 상황 · 공통 상자 · 직무 상자
    btns = [c["accessory"] for c in job_box["components"] if c["type"] == 9]
    assert [(b["label"], b["custom_id"]) for b in btns] == [("답변", "iv:42:20261221:0"), ("답변", "iv:42:20261221:1")]

    monkeypatch.setattr(h, "_get_deps", lambda: {"repo": repo, "solvedac": None, "notion": None})
    monkeypatch.setattr(mission_mod, "today_kst", lambda: D)

    def click(cid, who="42"):
        payload = {"type": 3, "application_id": "a", "token": "t", "member": {"user": {"id": who}},
                   "data": {"custom_id": cid}}
        return json.loads(h.handler(_event(payload), None)["body"])
    res = click("iv:42:20261221:1")
    assert res["type"] == 9 and res["data"]["custom_id"] == "interview:cs_basic:1"
    assert "TCP와 UDP" in res["data"]["components"][0]["content"]
    assert "본인 미션" in click("iv:42:20261221:1", who="7")["data"]["content"]
    assert "지난 미션" in click("iv:42:20261220:1")["data"]["content"]

    # 버튼으로 온 2번째 질문을 채점, 통과 못 하면 3일 뒤 다시
    low = lambda prompt, spec: {"score": 40, "good": "", "missing": ["예시 부족"], "model_answer": "", "followup": ""}  # noqa: E731
    out = interview.submit_answer("42", "cs_basic", ANSWER, repo, None, low, D, "t", index=1)
    assert out["view"]["question"] == "TCP와 UDP의 차이는?" and not out["updated"]
    assert repo.due_weak(uid, D) == [] and len(repo.due_weak(uid, D + dt.timedelta(days=3))) == 1
    later = D + dt.timedelta(days=3)
    retry = retry_items(repo, uid, later, [], {"cs_basic": 1})
    assert retry[0]["title"] == "TCP와 UDP의 차이는?" and retry[0]["retry"] is True
    assert retry_items(repo, uid, later, [], {"cs_basic": 0}) == []  # 꺼 둔 종류는 다시 내지 않는다
    v = mission_view("42", later, retry)
    assert v["rows"][0]["meta"].startswith("🔁 다시") and v["answers"][0]["label"] == "🔁 CS 기본 답변하기"
    repo.missions[(uid, later)] = {"items": retry}
    high = lambda prompt, spec: {"score": 90, "good": "좋아요", "missing": [], "model_answer": "", "followup": ""}  # noqa: E731
    assert interview.submit_answer("42", "cs_basic", ANSWER, repo, None, high, later, "t", index=0)["updated"]
    assert repo.due_weak(uid, later + dt.timedelta(days=30)) == []  # 통과하면 약점 목록에서 빠진다
    done = mission_message(mission_view("42", later, retry))
    assert "✅ ~~" in message_text(done) and "iv:" not in json.dumps(done)  # 통과하면 버튼이 사라진다


def test_buttons_only_on_bot_webhooks(monkeypatch):
    from channels import discord as d
    sent = []
    monkeypatch.setattr(d, "_send", lambda url, method, payload: sent.append((url, payload)) or {"id": "1"})
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "https://hook/default")
    msg = {"content": "x", "components": [{"type": 1, "components": []}]}
    d.post("https://hook/default", msg)
    d.post("https://hook/study", msg)
    d.edit("https://hook/study", "9", msg)
    assert sent[0] == ("https://hook/default?wait=true", {"content": "x"})
    assert sent[1][0] == "https://hook/study?wait=true&with_components=true" and "components" in sent[1][1]
    assert sent[2][0] == "https://hook/study/messages/9?with_components=true"


class StoredRepo(Repo):
    """실제 저장소처럼 읽을 때마다 복사본을 준다 (채점 중 다른 요청이 쓴 내용이 보이도록)"""
    def get_mission(self, uid, day):
        import copy
        return copy.deepcopy(self.mission)

    def update_mission_items(self, uid, day, items):
        import copy
        self.mission["items"] = copy.deepcopy(items)


def test_grading_keeps_items_completed_while_ai_was_thinking():
    repo = StoredRepo(items() + [{"type": "algorithm", "source": "boj", "id": 1182, "title": "x", "status": "todo"}])

    def ask(prompt, spec):  # AI가 채점하는 동안 커밋 웹훅이 백준 문제를 완료 처리했다
        repo.mission["items"][-1]["status"] = "done"
        return {"score": 90, "missing": []}

    out = interview.submit_answer("42", "cs_basic", ANSWER, repo, FakeNotion(), ask, D, "t")
    saved = repo.mission["items"]
    assert out["updated"] and saved[1]["status"] == "done" and saved[1]["score"] == 90
    assert saved[-1]["status"] == "done"  # 덮어쓰지 않았다
    assert out["mission"]["items"][-1]["status"] == "done"  # 메시지도 최신 상태로 그린다


def test_failed_ai_call_refunds_daily_quota():
    repo = Repo(items())
    repo.ai_limit_override = 1

    def broken(prompt, spec):
        raise RuntimeError("AI down")

    out = interview.submit_answer("42", "cs_basic", ANSWER, repo, FakeNotion(), broken, D, "t")
    assert out["view"]["score"] is None and repo._ai == 0
    # 횟수가 돌아왔으니 한도 1이어도 다시 제출할 수 있다
    ok = interview.submit_answer("42", "cs_basic", ANSWER, repo, FakeNotion(),
                                 lambda p, spec: {"score": 80, "missing": []}, D, "t")
    assert ok["updated"] and repo._ai == 1
