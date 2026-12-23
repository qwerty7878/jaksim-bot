"""AI 코드 리뷰 테스트 (네트워크 없이)"""

import json
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

from core.review import ReviewError, build_prompt, language_of, review_view, solution_paths
from channels.discord import review_message
import test_github as tg  # 웹훅 테스트 도구 재사용

PATHS = [
    "백준/Silver/20310. 타노스/README.md",
    "백준/Silver/20310. 타노스/input1.txt",
    "백준/Silver/20310. 타노스/output1.txt",
    "백준/Silver/20310. 타노스/타노스.py",
]


def test_solution_paths_picks_only_code():
    assert solution_paths(PATHS, "boj", 20310) == ["백준/Silver/20310. 타노스/타노스.py"]
    assert solution_paths(PATHS, "boj", 1000) == []


def test_prompt_and_language():
    p = build_prompt("타노스", 20310, 8, "Python", "print(1)")
    assert "20310" in p and "실버3" in p and "print(1)" in p
    assert language_of("a/b/Main.java") == "Java"


GOOD = {"score_efficiency": 38, "score_readability": 22, "score_quality": 14, "score_robustness": 8,
        "complexity": "O(N)", "alternative": "a", "improvements": ["x", "y", "z", "w"],
        "interview_question": "q", "improved_code": "```python\nprint(1)  # 개선\n```"}


def test_review_view_scores_and_improved_code_file():
    v = review_view("42", "타노스", GOOD, language="Python", problem_id=20310)
    assert v["score"] == 82 and v["breakdown"] == "효율 38/40 · 가독성 22/30 · 코드 품질 14/20 · 견고성 8/10"
    assert v["file"] == {"name": "SPOILER_20310_improved.py", "content": "print(1)  # 개선\n"}
    msg = review_message(v)
    assert "👍 **82점**" in msg["content"] and msg["content"].count("🧹") == 3
    assert "||⏱ O(N)" in msg["content"] and "첨부 파일" in msg["content"]
    assert msg["allowed_mentions"] == {"users": []} and msg["_file"]["name"].startswith("SPOILER_")


def test_high_score_has_no_file_and_scores_are_clamped():
    best = {**GOOD, "score_efficiency": 99, "score_readability": 30, "score_quality": 20, "score_robustness": 10}
    v = review_view("42", "t", best)
    assert v["score"] == 100 and v["file"] is None
    assert "🏆" in review_message(v)["content"] and "_file" not in review_message(v)


def test_rate_limited_review_says_so():
    v = review_view("42", "타노스", None, "rate_limited")
    assert "한도" in review_message(v)["content"]


def test_push_enqueues_review_for_newly_solved(monkeypatch):
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "https://hook")
    monkeypatch.setenv("OPENAI_API_KEY", "k")
    mission = {"messageId": "m1", "items": [
        {"type": "algorithm", "source": "boj", "id": 20310, "title": "타노스", "level": 8, "status": "todo"}]}
    body = json.dumps({"after": "abc", "repository": {"full_name": "qwerty7878/Algorithm"},
                       "commits": [{"added": PATHS, "modified": []}]})
    import hmac, hashlib
    sig = "sha256=" + hmac.new(b"s3cret", body.encode(), hashlib.sha256).hexdigest()
    headers = {"x-github-event": "push", "x-hub-signature-256": sig}
    jobs = []
    repo = tg.PushRepo(mission)
    tg.handler_module.github_push(headers, body, repo, send_edit=lambda *a: None, send_post=lambda *a: None,
                                  enqueue=jobs.append)
    assert jobs == [{"repo": "qwerty7878/algorithm", "sha": "abc", "path": PATHS[3], "discord_id": "42",
                     "user_id": "u1", "title": "타노스", "problem_id": 20310, "level": 8}]
    # Redeliver 때는 리뷰를 또 만들지 않는다
    tg.handler_module.github_push(headers, body, repo, send_edit=lambda *a: None, send_post=lambda *a: None,
                                  enqueue=jobs.append)
    assert len(jobs) == 1


def test_run_code_review_posts_result_and_handles_errors(monkeypatch):
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "https://hook")
    posts = []
    job = {"repo": "a/b", "sha": "s", "path": "백준/Silver/1. x/x.py", "discord_id": "42",
           "title": "x", "problem_id": 1, "level": 8}
    repo = tg.PushRepo(None)
    res = tg.handler_module.run_code_review(job, send_post=lambda u, p: posts.append(p),
                                            fetch=lambda *a: "code", ask=lambda prompt: GOOD, repo=repo)
    assert res["ok"] and "**82점**" in posts[0]["content"] and posts[0]["_file"]["name"] == "SPOILER_1_improved.py"

    def limited(prompt):
        raise ReviewError("rate_limited")
    tg.handler_module.run_code_review(dict(job, sha="s2"), send_post=lambda u, p: posts.append(p),
                                      fetch=lambda *a: "code", ask=limited, repo=repo)
    assert "한도" in posts[1]["content"]

    # 같은 커밋·문제로 다시 불리면(비동기 재시도) 리뷰를 또 올리지 않는다
    again = tg.handler_module.run_code_review(job, send_post=lambda u, p: posts.append(p),
                                              fetch=lambda *a: "code", ask=lambda prompt: GOOD, repo=repo)
    assert again.get("duplicate") and len(posts) == 2

    # 하루 AI 한도를 넘으면 AI를 부르지 않고 안내만 한다
    called = []
    quota_repo = tg.PushRepo(None)
    quota_repo.ai_limit_override = 0
    tg.handler_module.run_code_review(dict(job, user_id="u1", sha="s3"), send_post=lambda u, p: posts.append(p),
                                      fetch=lambda *a: "code", ask=lambda p: called.append(p), repo=quota_repo)
    assert not called and "AI 횟수" in posts[-1]["content"]


def test_ask_gemini_retries_without_thinking_on_400(monkeypatch):
    import io
    import urllib.error
    from core import review
    calls = []

    def fake_post(url, key, body, timeout):
        calls.append(json.loads(json.dumps(body)))
        if "thinkingConfig" in body["generationConfig"]:
            raise urllib.error.HTTPError(url, 400, "bad", {}, io.BytesIO(b"unknown thinkingLevel"))
        return {"candidates": [{"content": {"parts": [{"text": '{"complexity":"O(N)"}'}]}}]}

    monkeypatch.setattr(review, "_post", fake_post)
    assert review.ask_gemini("p", api_key="k", sleep=lambda s: None)["complexity"] == "O(N)"
    assert "thinkingConfig" in calls[0]["generationConfig"] and "thinkingConfig" not in calls[1]["generationConfig"]


def test_billing_error_message():
    assert "결제" in review_message(review_view("42", "t", None, "billing"))["content"]



def test_ask_gemini_falls_back_to_lite_model_when_busy(monkeypatch):
    import io
    import urllib.error
    from core import review
    urls = []

    def fake_post(url, key, body, timeout):
        urls.append(url)
        if "flash-lite-latest" in url:
            raise urllib.error.HTTPError(url, 503, "busy", {}, io.BytesIO(b"overloaded"))
        return {"candidates": [{"content": {"parts": [{"text": '{"complexity":"O(1)"}'}]}}]}

    monkeypatch.setattr(review, "_post", fake_post)
    assert review.ask_gemini("p", api_key="k", sleep=lambda s: None)["complexity"] == "O(1)"
    assert [u.split("/models/")[1].split(":")[0] for u in urls] == \
        ["gemini-flash-lite-latest", "gemini-flash-lite-latest", "gemini-flash-latest"]


def test_ask_gemini_moves_to_other_model_on_timeout(monkeypatch):
    from core import review
    urls = []

    def fake_post(url, key, body, timeout):
        urls.append(url)
        if "flash-lite-latest" in url:
            raise TimeoutError("The read operation timed out")
        return {"candidates": [{"content": {"parts": [{"text": '{"complexity":"O(1)"}'}]}}]}

    monkeypatch.setattr(review, "_post", fake_post)
    assert review.ask_gemini("p", api_key="k", sleep=lambda s: None)["complexity"] == "O(1)"
    assert len(urls) == 2 and "flash-latest" in urls[1] and "lite" not in urls[1]


def test_multipart_post_shape(monkeypatch):
    from channels import discord
    sent = {}

    class Res:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return b'{"id": "123"}'

    def fake_urlopen(req, timeout):
        sent["ct"], sent["data"], sent["url"] = req.headers["Content-type"], req.data, req.full_url
        return Res()

    monkeypatch.setattr(discord.urllib.request, "urlopen", fake_urlopen)
    mid = discord.post("https://hook", {"content": "hi", "_file": {"name": "SPOILER_1_improved.py", "content": "x"}})
    assert mid == "123" and sent["url"].endswith("?wait=true") and sent["ct"].startswith("multipart/form-data")
    assert b'filename="SPOILER_1_improved.py"' in sent["data"] and b'"_file"' not in sent["data"]



def test_ask_openai_strict_schema_and_parse(monkeypatch):
    from core import review
    sent = {}

    def fake(body, key, timeout):
        sent.update(body)
        return {"choices": [{"message": {"content": '{"complexity": "O(N)"}'}}]}

    monkeypatch.setattr(review, "_openai_post", fake)
    assert review.ask_openai("p", api_key="k")["complexity"] == "O(N)"
    fmt = sent["response_format"]["json_schema"]
    assert sent["model"] == "gpt-6-luna" and fmt["strict"] is True
    assert fmt["schema"]["additionalProperties"] is False
    assert set(fmt["schema"]["required"]) == set(fmt["schema"]["properties"])


def test_openai_insufficient_quota_is_billing(monkeypatch):
    import io
    import urllib.error
    from core import review

    def fake(body, key, timeout):
        raise urllib.error.HTTPError("u", 429, "q", {}, io.BytesIO(b'{"error":{"code":"insufficient_quota"}}'))

    monkeypatch.setattr(review, "_openai_post", fake)
    try:
        review.ask_openai("p", api_key="k")
        assert False
    except review.ReviewError as e:
        assert e.code == "billing"


def test_ask_ai_falls_through_providers(monkeypatch):
    from core import review
    monkeypatch.setenv("OPENAI_API_KEY", "a")
    monkeypatch.setenv("GEMINI_API_KEY", "b")
    monkeypatch.delenv("AI_PROVIDERS", raising=False)
    calls = []

    def gpt(prompt, deadline_at=None):
        calls.append("openai")
        raise review.ReviewError("busy")

    def gem(prompt, deadline_at=None):
        calls.append("gemini")
        return {"complexity": "ok"}

    monkeypatch.setitem(review.PROVIDERS, "openai", ("OPENAI_API_KEY", gpt))
    monkeypatch.setitem(review.PROVIDERS, "gemini", ("GEMINI_API_KEY", gem))
    assert review.ask_ai("p") == {"complexity": "ok"} and calls == ["openai", "gemini"]

    monkeypatch.setenv("AI_PROVIDERS", "gemini,openai")
    assert review.available_providers() == ["gemini", "openai"]
    monkeypatch.delenv("GEMINI_API_KEY")
    assert review.available_providers() == ["openai"]


class _Clock:
    """가짜 시계: 요청이 타임아웃까지 응답하지 않는 상황을 즉시 흉내 낸다"""
    def __init__(self):
        self.now = 1000.0
        self.timeouts = []

    def monotonic(self):
        return self.now

    def hang(self, timeout):
        self.timeouts.append(timeout)
        self.now += timeout
        raise TimeoutError("The read operation timed out")


def test_ask_ai_total_wait_stays_within_deadline(monkeypatch):
    """GPT·Gemini·대체 모델이 모두 멈춰도 전체 대기가 AI_DEADLINE을 넘지 않는다 (Lambda 90초 제한)"""
    import time as time_mod
    from core import review
    clock = _Clock()
    monkeypatch.setattr(time_mod, "monotonic", clock.monotonic)
    monkeypatch.setenv("OPENAI_API_KEY", "k")
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    monkeypatch.setattr(review, "_openai_post", lambda body, key, timeout: clock.hang(timeout))
    monkeypatch.setattr(review, "_post", lambda url, key, body, timeout: clock.hang(timeout))
    start = clock.now
    with pytest.raises(ReviewError) as e:
        review.ask_ai("p", spec={"score": "integer"})
    assert e.value.code == "timeout"
    assert clock.now - start <= review.AI_DEADLINE
    assert review.AI_DEADLINE + 16 + 20 < 90  # 노션 조회·디스코드 전송까지 더해도 Lambda 제한 안


def test_ask_ai_deadline_when_gpt_busy_and_gemini_hangs(monkeypatch):
    import io
    import time as time_mod
    import urllib.error
    from core import review
    clock = _Clock()
    monkeypatch.setattr(time_mod, "monotonic", clock.monotonic)
    monkeypatch.setenv("OPENAI_API_KEY", "k")
    monkeypatch.setenv("GEMINI_API_KEY", "k")

    def busy(body, key, timeout):
        clock.now += 1
        raise urllib.error.HTTPError("u", 503, "busy", {}, io.BytesIO(b"busy"))

    monkeypatch.setattr(review, "_openai_post", busy)
    monkeypatch.setattr(review, "_post", lambda url, key, body, timeout: clock.hang(timeout))
    start = clock.now
    with pytest.raises(ReviewError):
        review.ask_ai("p", spec={"score": "integer"})
    assert clock.now - start <= review.AI_DEADLINE and len(clock.timeouts) >= 1


def test_ask_vision_total_wait_stays_within_deadline(monkeypatch):
    import time as time_mod
    from core import review, vision
    clock = _Clock()
    monkeypatch.setattr(time_mod, "monotonic", clock.monotonic)
    monkeypatch.setenv("OPENAI_API_KEY", "k")
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    monkeypatch.setattr(vision, "_post", lambda url, body, headers, timeout: clock.hang(timeout))
    start = clock.now
    with pytest.raises(ReviewError):
        vision.ask_vision("p", b"img", "image/png", {"ok": "string"})
    assert clock.now - start <= review.AI_DEADLINE


def test_failed_code_review_refunds_quota(monkeypatch):
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "https://hook")
    job = {"repo": "a/b", "sha": "s", "path": "백준/Silver/1. x/x.py", "discord_id": "42", "user_id": "u1",
           "title": "x", "problem_id": 1, "level": 8}
    repo = tg.PushRepo(None)

    def busy(prompt):
        raise ReviewError("busy")
    tg.handler_module.run_code_review(job, send_post=lambda u, p: None, fetch=lambda *a: "code", ask=busy, repo=repo)
    assert repo._ai == 0


def test_gemini_is_tried_within_deadline_when_gpt_times_out(monkeypatch):
    """GPT가 끝까지 응답하지 않아도 전체 마감(45초) 안에 Gemini가 충분한 시간을 받아 실제로 채점한다"""
    import time as time_mod
    from core import review
    clock = _Clock()
    monkeypatch.setattr(time_mod, "monotonic", clock.monotonic)
    monkeypatch.setenv("OPENAI_API_KEY", "k")
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    gemini_timeouts = []

    def gemini_ok(url, key, body, timeout):
        gemini_timeouts.append(timeout)
        clock.now += 3  # Gemini는 3초 만에 답한다
        return {"candidates": [{"content": {"parts": [{"text": '{"score": 80}'}]}}]}

    monkeypatch.setattr(review, "_openai_post", lambda body, key, timeout: clock.hang(timeout))
    monkeypatch.setattr(review, "_post", gemini_ok)
    start = clock.now
    assert review.ask_ai("p", spec={"score": "integer"}) == {"score": 80}
    gpt_wait = clock.timeouts[0]
    print(f"GPT 대기 {gpt_wait}s → Gemini 타임아웃 {gemini_timeouts[0]:.0f}s, 총 {clock.now - start:.0f}s")
    assert gpt_wait <= 25 and gemini_timeouts[0] >= 15 and clock.now - start <= review.AI_DEADLINE


def test_vision_tries_gemini_when_gpt_times_out(monkeypatch):
    import time as time_mod
    from core import review, vision
    clock = _Clock()
    monkeypatch.setattr(time_mod, "monotonic", clock.monotonic)
    monkeypatch.setenv("OPENAI_API_KEY", "k")
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    calls = []

    def post(url, body, headers, timeout):
        calls.append((url, timeout))
        if "openai" in url:
            return clock.hang(timeout)
        clock.now += 3
        return {"candidates": [{"content": {"parts": [{"text": '{"ok": "yes"}'}]}}]}

    monkeypatch.setattr(vision, "_post", post)
    start = clock.now
    assert vision.ask_vision("p", b"img", "image/png", {"ok": "string"}) == {"ok": "yes"}
    assert calls[0][1] <= 25 and calls[1][1] >= 15 and clock.now - start <= review.AI_DEADLINE
