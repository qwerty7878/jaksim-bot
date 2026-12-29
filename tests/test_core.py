"""core 로직 테스트 (네트워크·AWS 없이 가짜 객체로)."""

import datetime as dt
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.commands import handle_command
from core.mission import build_mission, format_mission, mission_view
from core.recommend import build_query, pick_algorithm, pick_sql
from core.solvedac import SolvedAcError, normalize_problem
from core.tiers import level_to_korean, level_to_str, str_to_level


# ── 가짜 의존성 ──
class FakeSolvedAc:
    def __init__(self, level=8, handle="hj_solved", missing=False, error=None, results=None):
        self.level, self.handle, self.missing, self.error = level, handle, missing, error
        self.results = results  # query -> problem | None
        self.queries = []

    def lookup_user(self, boj_id):
        if self.error:
            raise SolvedAcError(self.error)
        if self.missing:
            return None
        return {"handle": self.handle, "level": self.level}

    def random_problem(self, query):
        self.queries.append(query)
        if self.results is not None:
            return self.results.get(query)
        n = len(self.queries)
        return {"id": 1000 + n, "title": f"문제{n}", "level": 8}


class FakeRepo:
    def __init__(self):
        self.saved = None

    def save_profile(self, discord_id, boj_id, solved_handle, level, source):
        created = self.saved is None
        self.saved = (discord_id, boj_id, solved_handle, level, source)
        return "user-1", created


# ── 티어 ──
@pytest.mark.parametrize("level,text", [(1, "b5"), (6, "s5"), (8, "s3"), (13, "g3"), (30, "r1")])
def test_level_and_tier_round_trip(level, text):
    assert level_to_str(level) == text
    assert str_to_level(text) == level


def test_level_to_korean():
    assert level_to_korean(8) == "실버3"


def test_invalid_tier():
    with pytest.raises(ValueError):
        str_to_level("x9")


# ── v4 응답 정규화 ──
def test_normalize_problem_uses_boj_number_and_korean_title():
    p = {
        "problemId": 555,
        "judgeIds": [{"ojId": "atcoder", "problemId": "abc"}, {"ojId": "boj", "problemId": "1931"}],
        "level": 8,
        "titles": [
            {"language": "en", "title": "Meeting Room", "isOriginal": False},
            {"language": "ko", "title": "회의실 배정", "isOriginal": True},
        ],
    }
    assert normalize_problem(p) == {"id": 1931, "title": "회의실 배정", "level": 8}


def test_normalize_problem_falls_back_to_original_title():
    p = {"problemId": 10, "judgeIds": [], "level": 3, "titles": [{"language": "en", "title": "A", "isOriginal": True}]}
    assert normalize_problem(p) == {"id": 10, "title": "A", "level": 3}


# ── 추천 ──
def test_build_query_is_short_enough_for_app_search():
    q = build_query("hj", 6, 7)
    assert q == "*s5..s4 -@hj s#300.."
    assert len(q) <= 100 and len(q.split()) <= 8


def test_theme_query_fits_app_search_limit():
    from core.recommend import POPULAR, THEMES
    for t in THEMES:
        q = build_query("a" * 20, 10, 13, POPULAR, t)
        assert len(q) <= 100 and len(q.split()) <= 8


def test_pick_algorithm_three_slots_around_base_level():
    from core.recommend import THEMES
    client = FakeSolvedAc()
    picked = pick_algorithm(client, "hj", 13)  # 골드3 기준
    assert [p["label"] for p in picked] == ["쉬움", "적당", "도전"]
    assert client.queries[0].startswith("*s4..s1")
    assert client.queries[1].startswith("*s2..g5")
    assert client.queries[2].startswith("*g5..g3")
    themes = [q.split("#")[-1] for q in client.queries[:3]]
    assert len(set(themes)) == 3 and set(themes) <= set(THEMES)  # 문제마다 다른 테마
    assert all("s#3000.." in q for q in client.queries[:3])


def test_pick_algorithm_relaxes_popularity_then_theme():
    class Client:
        def __init__(self):
            self.queries = []

        def random_problem(self, q):
            self.queries.append(q)
            if q == build_query("hj", 7, 10, 300):
                return {"id": 7, "title": "t", "level": 9}
            if len(self.queries) == 1:
                raise SolvedAcError("http_400")  # 검색어를 거절해도 다음 조건으로 넘어간다
            return None
    c = Client()
    assert [p["id"] for p in pick_algorithm(c, "hj", 13, 1)] == [7]
    assert [q.split("s#")[1].split("..")[0] for q in c.queries] == ["3000", "3000", "1000", "1000", "1000", "300"]


def test_pick_algorithm_still_raises_on_outage():
    class Down:
        def random_problem(self, q):
            raise SolvedAcError("network")
    with pytest.raises(SolvedAcError):
        pick_algorithm(Down(), "hj", 13)


def test_sql_list_starts_at_level_3_and_skips_level_1():
    from core.recommend import SQL_START, load_sql_problems
    problems = load_sql_problems()
    levels = [p["level"] for p in problems]
    assert len({p["id"] for p in problems}) == len(problems)
    assert list(dict.fromkeys(levels)) == [3, 4, 5, 2]
    assert pick_sql(problems, SQL_START)["level"] == 3
    assert pick_sql(problems, SQL_START + dt.timedelta(days=len(problems))) == problems[0]  # 한 바퀴 돌면 처음부터


def test_pick_sql_rotates_by_date():
    problems = [{"id": 1, "title": "a"}, {"id": 2, "title": "b"}]
    d = dt.date(2026, 12, 19)
    assert pick_sql(problems, d) != pick_sql(problems, d + dt.timedelta(days=1))
    assert pick_sql([], d) is None


# ── 미션 ──
def test_build_and_format_mission_uses_solved_handle():
    client = FakeSolvedAc()
    profile = {"bojHandle": "hj", "solvedHandle": "hj_solved", "baseLevel": 8, "discordId": "42", "githubRepo": "hj/algo",
               "settings": {"habits": []}}
    sql = [{"id": 59034, "title": "모든 레코드 조회하기"}]
    day = dt.date(2026, 12, 19)
    items = build_mission(client, profile, day, sql)
    assert items[0]["verifier"] == "github_commit"
    assert "-@hj_solved" in client.queries[0]
    assert len(items) == 4 and items[-1]["type"] == "sql"
    text = format_mission("42", day, items)
    assert "12/19 (토)" in text and "<@42>" in text and "0/4" in text
    assert "acmicpc.net/problem/" in text and "lessons/59034" in text


def test_mission_view_card():
    items = [
        {"type": "algorithm", "id": 6615, "title": "콜라츠 추측", "level": 8, "label": "쉬움", "status": "done"},
        {"type": "algorithm", "id": 11690, "title": "LCM", "level": 13, "label": "도전", "status": "todo"},
    ]
    now = dt.datetime(2026, 12, 19, 8, 0, tzinfo=dt.timezone(dt.timedelta(hours=9)))
    v = mission_view("42", dt.date(2026, 12, 19), items, 13, now)
    assert v["title"] == "📅 12/19 (토) 오늘의 미션"
    assert v["progress_bar"] == "▰▱" and (v["done"], v["total"]) == (1, 2)
    assert v["time_left"] == "15시간 남음"
    assert v["rows"][0] == {"text": "콜라츠 추측", "meta": "실버3", "url": "https://www.acmicpc.net/problem/6615", "done": True,
                            "group": "job", "button": None}
    assert "골드3" in v["footer"]


# ── /등록 ──
def test_register_uses_solvedac_tier_and_handle():
    repo = FakeRepo()
    msg = handle_command("등록", "42", {"백준아이디": "hj"}, repo=repo, solvedac=FakeSolvedAc(level=13))
    assert repo.saved == ("42", "hj", "hj_solved", 13, "solvedac")
    assert "골드3" in msg and "등록 완료" in msg


def test_register_with_manual_tier():
    repo = FakeRepo()
    msg = handle_command("등록", "42", {"백준아이디": "hj", "기준티어": "s4"}, repo=repo, solvedac=FakeSolvedAc(level=13))
    assert repo.saved[3] == 7 and repo.saved[4] == "manual"
    assert "실버4" in msg


def test_register_unknown_handle():
    repo = FakeRepo()
    msg = handle_command("등록", "42", {"백준아이디": "nobody"}, repo=repo, solvedac=FakeSolvedAc(missing=True))
    assert repo.saved is None and "찾지 못했어요" in msg


def test_register_reports_error_code():
    msg = handle_command("등록", "42", {"백준아이디": "hj"}, repo=FakeRepo(), solvedac=FakeSolvedAc(error="unauthorized"))
    assert "unauthorized" in msg


def test_register_bad_manual_tier():
    msg = handle_command("등록", "42", {"백준아이디": "hj", "기준티어": "zz"}, repo=FakeRepo(), solvedac=FakeSolvedAc())
    assert "티어 형식" in msg



def test_mission_without_github_uses_solvedac_and_skips_sql():
    profile = {"bojHandle": "hj", "baseLevel": 8, "discordId": "42", "settings": {"habits": []}}
    items = build_mission(FakeSolvedAc(), profile, dt.date(2026, 12, 19), [{"id": 1, "title": "s"}])
    assert all(i["verifier"] == "solvedac" for i in items) and not any(i["type"] == "sql" for i in items)


def test_frontend_pack_skips_sql_and_java_questions():
    from core import interview
    profile = {"bojHandle": "hj", "baseLevel": 8, "goal": "frontend", "githubRepo": "hj/a"}
    items = build_mission(FakeSolvedAc(), profile, dt.date(2026, 12, 19), [{"id": 1, "title": "s"}])
    assert not any(i["type"] == "sql" for i in items)
    for k in range(40):  # 40일치 CS 기본 질문 중 자바는 하나도 없어야 한다
        qs = interview.todays_questions(dt.date(2026, 12, 21) + dt.timedelta(days=k), None, ["자바", "Spring", "스프링"])
        assert all("자바" not in q["category"] for q in qs if q["track"] == "cs_basic")


def test_has_solved_uses_random_problem(monkeypatch):
    from core.solvedac import NO_MATCH, SolvedAcClient
    calls = []

    def fake_get(self, path, params=None, quiet_404=None):
        calls.append((path, params["q"], quiet_404))
        if params["q"].endswith("id:1000"):
            return {"problemId": 1000}
        raise SolvedAcError("not_found", '{"error":{"code":"NOT_FOUND","message":"%s"}}' % NO_MATCH)
    monkeypatch.setattr(SolvedAcClient, "_get", fake_get)
    c = SolvedAcClient("id", "secret")
    assert c.has_solved("hj", 1000) is True and c.has_solved("hj", 2000) is False
    assert calls[0] == ("/search/random-problem", "@hj id:1000", NO_MATCH)


def _http_404(monkeypatch, body: str):
    import io
    import urllib.error
    import urllib.request

    def fake_urlopen(req, timeout=None):
        raise urllib.error.HTTPError(req.full_url, 404, "Not Found", {}, io.BytesIO(body.encode()))
    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)


def test_has_solved_unsolved_404_is_quiet_false(monkeypatch, capsys):
    from core.solvedac import SolvedAcClient
    _http_404(monkeypatch, '{"error":{"code":"NOT_FOUND","message":"No problem matches the query."}}')
    assert SolvedAcClient("id", "secret").has_solved("hj", 2000) is False
    assert capsys.readouterr().out == ""  # 안 푼 문제는 정상 결과라 로그가 없다


def test_has_solved_other_404_logs_warn_and_raises(monkeypatch, capsys):
    from core.solvedac import SolvedAcClient
    _http_404(monkeypatch, "404 Not Found")
    with pytest.raises(SolvedAcError):
        SolvedAcClient("id", "secret").has_solved("hj", 2000)
    assert '"level": "warn"' in capsys.readouterr().out
