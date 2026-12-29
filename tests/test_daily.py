"""밤 리마인드 · 자정 판정 · 연속 기록 테스트"""

import datetime as dt
import importlib.util
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from channels.discord import message_text, mission_message, remind_message, summary_message
from core.daily import judge, next_streak, remind_view, summary_view
from core.mission import KST, mission_view

spec = importlib.util.spec_from_file_location("sched2", os.path.join(ROOT, "functions", "scheduler_jobs", "handler.py"))
sched = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sched)

D = dt.date(2026, 12, 19)


def items(*statuses):
    return [{"type": "algorithm", "id": 1000 + i, "title": f"문제{i}", "level": 8, "status": st}
            for i, st in enumerate(statuses)]


def test_judge_results():
    assert judge(items("done", "done")) == ("success", 2, 2)
    assert judge(items("done", "todo")) == ("fail", 1, 2)
    assert judge([]) == ("skip", 0, 0)


def test_streak_rules():
    prev = (D - dt.timedelta(days=1)).isoformat()
    assert next_streak({"streak": 4, "bestStreak": 4, "streakDate": prev}, D, "success") == (5, 5)
    assert next_streak({"streak": 4, "bestStreak": 9, "streakDate": "2026-12-10"}, D, "success") == (1, 9)  # 끊긴 뒤
    assert next_streak({"streak": 4, "bestStreak": 9, "streakDate": prev}, D, "fail") == (0, 9)
    assert next_streak({}, D, "success") == (1, 1)


def test_remind_only_when_left():
    assert remind_view("1", items("done", "done"), 2) is None
    assert remind_view("1", [], 2) is None
    v = remind_view("1", items("done", "todo", "todo"), 2)
    msg = remind_message(v)["content"]
    assert "**2개**" in msg and "마감까지 2시간" in msg and msg.count("⬜") == 2 and "문제0" not in msg


def test_summary_message_sorted_and_silent():
    rows = [{"discordId": "2", "result": "fail", "done": 1, "total": 3, "streak": 0},
            {"discordId": "1", "result": "success", "done": 3, "total": 3, "streak": 5}]
    msg = summary_message(summary_view(D, rows))
    assert msg["content"].index("✅ <@1>") < msg["content"].index("❌ <@2>")
    assert "🔥 5일 연속" in msg["content"] and "성공 **1/2**명" in msg["content"]
    assert msg["allowed_mentions"] == {"users": []}


def test_morning_message_shows_streak():
    v = mission_view("1", D, items("todo"), 13, streak=3)
    assert "🔥 3일 연속 중" in message_text(mission_message(v))


from fakes import TenancyFake  # noqa: E402


class FakeRepo(TenancyFake):
    def __init__(self, missions, profiles):
        self.missions, self.profiles = missions, profiles
        self.results, self.streaks = {}, {}

    def list_profiles(self):
        return self.profiles

    def get_mission(self, uid, day):
        return self.missions.get(uid)

    def set_mission_result(self, uid, day, result, done, total):
        self.results[uid] = (result, done, total)

    def set_streak(self, uid, streak, best, day):
        self.streaks[uid] = (streak, best, day)


PROFILES = [{"userId": "a", "discordId": "1", "streak": 2, "bestStreak": 2, "streakDate": "2026-12-18"},
            {"userId": "b", "discordId": "2"},
            {"userId": "c", "discordId": "3"}]  # c는 미션 없음


def test_judge_job_updates_and_posts_once():
    repo = FakeRepo({"a": {"items": items("done", "done")}, "b": {"items": items("todo")}}, PROFILES)
    posts = []
    res = sched.judge(repo, "https://hook", D, send=lambda u, p: posts.append(p))
    assert res == {"job": "judge", "date": "2026-12-19", "judged": 2, "success": 1}
    assert repo.results == {"a": ("success", 2, 2), "b": ("fail", 0, 1)}
    assert repo.streaks["a"] == (3, 3, D) and repo.streaks["b"] == (0, 0, D)
    assert len(posts) == 1 and "🔥 3일 연속" in posts[0]["content"]


def test_evening_job_only_reminds_unfinished():
    repo = FakeRepo({"a": {"items": items("done")}, "b": {"items": items("todo", "done")}}, PROFILES)
    posts = []
    now = dt.datetime(2026, 12, 19, 22, 0, tzinfo=KST)
    res = sched.evening(repo, "https://hook", now, send=lambda u, p: posts.append(p))
    assert res["sent"] == 1 and "<@2>" in posts[0]["content"] and "마감까지 2시간" in posts[0]["content"]
