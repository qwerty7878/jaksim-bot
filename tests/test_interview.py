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
from channels.discord import grade_message, interview_modal, mission_message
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
    msg = mission_message(mission_view("1", D, items))["content"]
    assert "🙋 인성 · `/면접답변`" in msg and "📘 CS 기본 · `/면접답변`" in msg
    items[0].update(status="done", score=80)
    assert "· 🙋 인성 · 80점~~" in mission_message(mission_view("1", D, items))["content"]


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


def test_modal_shows_question_and_limits():
    m = interview_modal("cs_basic", "CS 기본", "가" * 120)
    comp = m["data"]["components"][0]["components"][0]
    assert m["data"]["custom_id"] == "interview:cs_basic"
    assert len(comp["label"]) <= 45 and len(comp["placeholder"]) <= 100 and len(m["data"]["title"]) <= 45
    generic = interview_modal("personality", "인성", None)["data"]["components"][0]["components"][0]
    assert "미션 메시지" in generic["label"]


def test_command_opens_modal_and_submit_is_deferred(monkeypatch):
    monkeypatch.setattr(h, "_get_deps", lambda: {"repo": Repo(items())})
    payload = {"type": 2, "application_id": "a", "token": "t", "member": {"user": {"id": "42"}},
               "data": {"name": "면접답변", "options": [{"name": "종류", "value": "personality"}]}}
    res = json.loads(h.handler(_event(payload), None)["body"])
    assert res["type"] == 9 and res["data"]["custom_id"] == "interview:personality"
    assert res["data"]["components"][0]["components"][0]["label"].startswith("1분 자기소개")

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
    assert job["options"] == {"answer": ANSWER, "track": "personality"}


def test_interview_stops_when_ai_quota_is_used_up():
    repo = Repo(items())
    repo.ai_limit_override = 0
    called = []
    out = interview.submit_answer("42", "cs_basic", ANSWER, repo, FakeNotion(), lambda *a, **k: called.append(a),
                                  D, "now")
    assert not called and "횟수" in out["view"]["note"] and not out["updated"]
