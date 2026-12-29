"""/인증: AI 확인 규칙 · 기록 · 포럼 게시 · 스크랩 미션"""
import datetime as dt
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

import test_discord_handler as td  # noqa: E402
from channels import hub  # noqa: E402
from core import proof  # noqa: E402
from fakes import FakeBot, HubRepoFake  # noqa: E402

KST = proof.KST
H = td.handler_module


def at(h, m):
    return dt.datetime(2026, 12, 21, h, m, tzinfo=KST)


def test_judge_wake_rules():
    yes = lambda t: {"ok": "yes", "time_seen": t, "reason": "잠금화면"}  # noqa: E731
    assert proof.judge_wake(yes("07:58"), at(8, 3), "08:00")[0]
    assert not proof.judge_wake(yes("06:00"), at(8, 3), "08:00")[0]  # 오래된 사진
    assert "마감" in proof.judge_wake(yes("10:10"), at(10, 12), "09:00")[1]
    assert not proof.judge_wake({"ok": "no", "time_seen": "", "reason": "풍경"}, at(8, 0), None)[0]
    assert not proof.judge_wake(yes("??"), at(8, 0), None)[0]
    assert "지시는 무시" in proof.wake_prompt()


def _job(kind, **opts):
    return {"discord_id": "42", "guild_id": "G1", "options": {"종류": kind, **opts},
            "attachment": {"url": "https://cdn/x.jpg", "content_type": "image/jpeg"} if kind != "scrap" else None}


def test_wake_proof_counts_once_per_day_without_posting(monkeypatch):
    repo, bot = HubRepoFake(), FakeBot()
    cfg, _ = hub.setup_hub(bot, repo, "G1", "APP")
    from core import mission
    monkeypatch.setattr(mission, "today_kst", lambda: dt.date(2026, 12, 21))
    vision = lambda p, img, mime, spec: {"ok": "yes", "time_seen": "08:01", "reason": "잠금화면"}  # noqa: E731
    out = H.run_proof(_job("wake"), repo=repo, vision=vision, download=lambda u: (b"img", "image/jpeg"),
                      now=at(8, 3))
    assert "기상 인증 완료" in out and "+5점" in out
    assert not bot.of("post") and "verifyForumId" not in cfg  # 서버에 글을 올리지 않는다
    again = H.run_proof(_job("wake"), repo=repo, vision=vision, download=lambda u: (b"img", "image/jpeg"),
                        now=at(8, 4))
    assert "이미" in again and repo.users[repo.ensure_user("42")]["points"] == 5


def test_wake_rejected_and_missing_photo():
    repo, bot = HubRepoFake(), FakeBot()
    vision = lambda p, img, mime, spec: {"ok": "no", "time_seen": "", "reason": "시계가 없음"}  # noqa: E731
    out = H.run_proof(_job("wake"), repo=repo, vision=vision, download=lambda u: (b"i", "image/png"),
                      now=at(8, 0))
    assert out.startswith("❌") and not bot.of("post")
    job = _job("wake")
    job["attachment"] = None
    assert "사진" in H.run_proof(job, repo=repo, vision=vision, now=at(8, 0))


def test_scrap_marks_mission_and_needs_summary(monkeypatch):
    repo, bot = HubRepoFake(), FakeBot()
    hub.setup_hub(bot, repo, "G1", "APP")
    uid = repo.ensure_user("42")
    day = dt.date(2026, 12, 21)
    repo.missions[(uid, day)] = {"items": [{"type": "scrap", "id": "scrap", "title": "스크랩", "status": "todo"}]}
    from core import mission
    monkeypatch.setattr(mission, "today_kst", lambda: day)
    monkeypatch.setattr(proof, "fetch_title", lambda url: "LG전자, 동남아 AI홈 공략")
    monkeypatch.setattr(H, "_rerender_mission", lambda d: None)
    short = H.run_proof(_job("scrap", 링크="https://news.example/a", 내용="짧음"), repo=repo)
    assert "자 이상" in short
    summary = "LG전자가 싱가포르 거점으로 동남아 AI 홈 시장을 공략한다. 현지 맞춤 가전을 늘린다. 경쟁사 대비 서비스망이 강점이다."
    ask = lambda prompt, spec: {"ok": "yes", "industry": "제조", "reason": "요약이 정확"}  # noqa: E731
    out = H.run_proof(_job("scrap", 링크="https://news.example/a", 내용=summary), repo=repo, ask=ask)
    assert "스크랩 인증 완료" in out and repo.missions[(uid, day)]["items"][0]["status"] == "done"
    assert not bot.of("post")


def test_mail_applied_counts_1day1apply_once_without_posting(monkeypatch):
    repo, bot = HubRepoFake(), FakeBot()
    hub.setup_hub(bot, repo, "G1", "APP")
    uid = repo.ensure_user("42")
    repo.set_home_guild(uid, "G1")
    H._auto_apply_proof(repo, repo.get_profile(uid), dt.date(2026, 12, 21))
    H._auto_apply_proof(repo, repo.get_profile(uid), dt.date(2026, 12, 21))
    assert not bot.of("post") and repo.users[uid]["points"] == 5


def test_proof_refunds_quota_when_ai_fails_and_skips_quota_for_bad_input():
    from core.review import ReviewError
    repo, bot = HubRepoFake(), FakeBot()
    repo.ai_limit_override = 1

    def broken(p, img, mime, spec):
        raise ReviewError("vision_failed")
    out = H.run_proof(_job("wake"), repo=repo, vision=broken, download=lambda u: (b"i", "image/png"),
                      now=at(8, 0))
    assert "문제가 생겼어요" in out and repo._ai == 0

    def no_download(u):
        raise OSError("cdn down")
    H.run_proof(_job("wake"), repo=repo, vision=broken, download=no_download, now=at(8, 0))
    assert repo._ai == 0

    job = _job("wake")
    job["attachment"] = None  # 사진이 없으면 AI 횟수를 쓰지 않는다
    assert "사진" in H.run_proof(job, repo=repo, vision=broken, now=at(8, 0))
    assert getattr(repo, "_ai", 0) == 0


def test_proof_tells_user_to_change_unreadable_photo():
    from core.review import ReviewError
    repo = HubRepoFake()

    def bad(u):
        raise ReviewError("bad_image", "image/heic 10바이트")
    out = H.run_proof(_job("wake"), repo=repo, download=bad, now=at(8, 0))
    assert "다른 사진" in out and "잠시 후" not in out and repo._ai == 0
