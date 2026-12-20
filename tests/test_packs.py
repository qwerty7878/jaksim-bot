"""직무 팩 · 직무 면접 질문 · 주간 정리 · 레벨"""
import datetime as dt
import importlib.util
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

from core import jobq  # noqa: E402
from core.jobs import FAMILIES, JOBS, job_label  # noqa: E402
from core.levels import level_of, level_text  # noqa: E402
from core.mission import build_mission, mission_view  # noqa: E402
from core.packs import pack_of  # noqa: E402
from fakes import HubRepoFake  # noqa: E402

D = dt.date(2026, 12, 21)
QS = [{"track": "personality", "id": 1, "title": "자기소개", "category": "자기소개"},
      {"track": "cs_basic", "id": 2, "title": "TCP", "category": "네트워크"},
      {"track": "job", "id": 20261221, "title": "퍼널 분석을 설명해 보세요", "key": ["a", "b", "c"], "category": "지표"}]


class NoCall:
    def random_problem(self, q):
        raise AssertionError("알고리즘이 없는 직무는 solved.ac를 부르지 않는다")


def test_taxonomy():
    assert all(j["family"] in FAMILIES for j in JOBS.values())
    assert job_label("marketing") == "📊 기획·마케팅 · 마케팅"


def test_marketing_pack_has_scrap_and_job_interview_no_algorithm():
    items = build_mission(NoCall(), {"job": "marketing"}, D, [], QS)
    kinds = [(i["type"], i.get("track")) for i in items]
    assert kinds == [("interview", "personality"), ("interview", "job")] + [("habit", None)] * 4
    assert [i["kind"] for i in items if i["type"] == "habit"] == ["wake", "apply", "exercise", "scrap"]
    v = mission_view("1", D, items)
    assert v["total"] == 6 and any("습관" in r["meta"] for r in v["rows"])


def test_backend_pack_unchanged_and_data_gets_job_question():
    assert pack_of({"job": "backend"})["algorithm"] and not pack_of({"job": "backend"})["job_interview"]
    assert pack_of({"job": "data"})["job_interview"] and pack_of({"job": "civil"})["algorithm"] is False


def test_job_question_generated_once_per_job_per_day():
    repo, calls = HubRepoFake(), []

    def ask(prompt, spec):
        calls.append(prompt)
        return {"title": "퍼널 분석이란?", "key": ["정의", "단계별 전환율", "개선 사례"], "category": "지표"}
    q1 = jobq.todays_job_question(repo, ask, "marketing", D)
    q2 = jobq.todays_job_question(repo, ask, "marketing", D)
    assert q1 == q2 and len(calls) == 1 and q1["track"] == "job" and len(q1["key"]) == 3
    assert jobq.todays_job_question(repo, lambda p, spec: {"title": "", "key": []}, "pm", D) is None
    assert jobq.todays_job_question(repo, lambda p, spec: (_ for _ in ()).throw(RuntimeError()), "md", D) is None


def test_job_track_grading_uses_key_and_job_label():
    from core import interview
    ref, _ = interview.reference_for({"track": "job", "key": ["정의", "전환율"]})
    assert ref == ["정의", "전환율"]
    prompt = interview.build_grade_prompt("job", "퍼널?", ref, "답", [], "마케팅 직무")
    assert "마케팅 직무 신입 채용의 직무 면접관" in prompt
    assert "백엔드" not in interview.build_grade_prompt("personality", "q", [], "a", [], "마케팅 직무")


def test_levels():
    assert level_of(0) == (1, 30) and level_of(100)[0] == 3 and level_of(10_000) == (8, None)
    assert "작심 Lv.2" in level_text(45)


def test_weekly_warns_then_ends_inactive_hub_study():
    spec = importlib.util.spec_from_file_location("sched3", os.path.join(ROOT, "functions", "scheduler_jobs", "handler.py"))
    sched = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sched)
    from fakes import FakeBot
    repo, bot = HubRepoFake(), FakeBot()
    a = repo.ensure_user("d1")
    sid = repo.create_hub_study("G", a, {"name": "s", "job": "backend", "family": "dev", "kind": "cs"})["studyId"]
    repo.update_study(sid, status="active", channelId="C1")
    assert sched.weekly(repo, D, bot)["warned"] == 1 and repo.studies[sid]["warnedAt"]
    assert sched.weekly(repo, D + dt.timedelta(days=7), bot)["ended"] == 1 and repo.studies[sid]["status"] == "ended"
    # 활동이 있으면 경고하지 않는다
    sid2 = repo.create_hub_study("G", a, {"name": "t", "job": "backend", "family": "dev", "kind": "cs"})["studyId"]
    repo.update_study(sid2, status="active", channelId="C2")
    repo.missions[(a, D - dt.timedelta(days=2))] = {"items": [{"status": "done"}]}
    assert sched.weekly(repo, D, bot)["warned"] == 0


def test_weekly_runs_without_bot_when_bot_client_fails(monkeypatch):
    spec = importlib.util.spec_from_file_location("sched4", os.path.join(ROOT, "functions", "scheduler_jobs", "handler.py"))
    sched = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sched)
    import channels.discord_bot as discord_bot

    def boom(*a, **k):  # SSM ParameterNotFound·AccessDenied 같은 AWS 오류 흉내
        raise RuntimeError("ParameterNotFound")
    monkeypatch.setattr(discord_bot, "BotClient", boom)
    repo = HubRepoFake()
    a = repo.ensure_user("d1")
    sid = repo.create_hub_study("G", a, {"name": "s", "job": "backend", "family": "dev", "kind": "cs"})["studyId"]
    repo.update_study(sid, status="active", channelId="C1")
    assert sched.weekly(repo, D)["warned"] == 1 and repo.studies[sid]["warnedAt"]
    assert sched.weekly(repo, D + dt.timedelta(days=7))["ended"] == 1 and repo.studies[sid]["status"] == "ended"
