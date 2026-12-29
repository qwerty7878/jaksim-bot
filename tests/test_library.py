"""개발 라운지의 CS 공부 자료 글: 내용·한도, 다시 실행, 중단 뒤 이어서, 미션 버튼 연결"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

import test_discord_handler as td  # noqa: E402
import test_study as ts  # noqa: E402
from channels.discord_bot import DiscordError  # noqa: E402
from core import library  # noqa: E402
from core.interview import load_bank  # noqa: E402
from fakes import FakeBot, HubRepoFake  # noqa: E402

GID = "G1"


def _repo():
    repo = HubRepoFake()
    cfg = {"guildId": GID, "lounges": {"dev": "F1"}, "loungeTags": {"dev": {"공부자료": "T9"}}}
    repo.list_guild_configs = lambda: [cfg, {"guildId": "G2"}]
    return repo


def _run(repo, bot):
    return library.run(repo, bot, sleep=lambda s: None)


def test_posts_cover_bank_within_limits_and_hide_answers():
    posts, bank = library.build(), load_bank("cs_basic")
    assert len(posts) == 9 and sum(p["count"] for p in posts) == len(bank)
    assert {i for p in posts for i in p["where"]} == {str(q["id"]) for q in bank}
    shown = json.dumps(posts, ensure_ascii=False)
    assert all(q["title"] in shown.replace('\\"', '"') for q in bank)
    assert not any(k in shown for q in bank for k in q["key"])  # 채점 핵심은 싣지 않는다
    for p in posts:
        assert all(len(m["embeds"][0]["description"]) <= 4096 and len(m["content"]) <= 2000 for m in p["messages"])


def test_rerun_changes_nothing_then_edits_only_changed(monkeypatch):
    repo, bot = _repo(), FakeBot()
    assert _run(repo, bot)["created"] == 9 and len(bot.of("post")) == 9
    again = FakeBot()
    assert _run(repo, again)["same"] == 9 and again.calls == []
    posts = library.build()
    posts[0]["messages"][0]["content"] += " 수정"
    monkeypatch.setattr(library, "build", lambda: posts)
    changed = FakeBot()
    out = _run(repo, changed)
    assert (out["updated"], out["same"]) == (1, 8) and not changed.of("post")
    assert len(changed.of("edit_message")) == len(posts[0]["messages"])


def test_resumes_after_failure_without_duplicate_posts():
    repo, bot = _repo(), FakeBot()

    def broken(channel, payload):
        raise DiscordError(429, "rate limited")
    bot.send = broken
    first = _run(repo, bot)
    assert first["failed"] == 6 and first["created"] == 3  # 메시지가 2개인 분야만 실패
    bot2 = FakeBot()
    second = _run(repo, bot2)
    assert second["failed"] == 0 and not bot2.of("post") and len(bot2.of("send")) == 6


def test_deleted_post_is_created_again(monkeypatch):
    repo = _repo()
    _run(repo, FakeBot())
    lib = repo.get_library(GID)
    lib["자바"]["hash"] = "old"
    repo.save_library(GID, lib)
    bot = FakeBot()

    def gone(c, **f):
        raise DiscordError(404, "Unknown Channel")
    bot.edit_channel = gone
    assert _run(repo, bot)["created"] == 1 and len(bot.of("post")) == 1


def test_study_button_links_to_lounge_only_for_dev(monkeypatch):
    h, repo = td.handler_module, _repo()
    _run(repo, FakeBot())
    uid = repo.ensure_user("42")
    repo.missions[(uid, ts.D)] = {"items": ts.ITEMS}
    monkeypatch.setattr(h, "_get_deps", lambda: {"repo": repo})

    def click(**extra):
        payload = {"type": 3, "application_id": "a", "token": "t", "member": {"user": {"id": "42"}},
                   "data": {"custom_id": "st:42:20261226"}, **extra}
        return json.loads(h.handler(td._event(payload), None)["body"])["data"]["embeds"]
    repo.set_job(uid, "backend")
    dns, _, adv = click(guild_id=GID)
    saved = repo.get_library(GID)["네트워크"]
    assert f"discord.com/channels/{GID}/{saved['threadId']}/" in dns["description"] and "네트워크" in dns["description"]
    assert "notion.so" in adv["description"]  # CS 심화는 그대로
    repo.users[uid]["homeGuildId"] = GID
    assert "개발 라운지" in click()[0]["description"]  # DM에서도
    repo.set_job(uid, "marketing")
    assert "DNS.md" in click(guild_id=GID)[0]["description"]  # 라운지를 못 보는 직군은 링크를 바로


def test_saved_library_survives_real_database_types(monkeypatch):
    import boto3
    import pytest
    moto = pytest.importorskip("moto")
    for k in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY"):
        monkeypatch.setenv(k, "x")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "ap-northeast-2")
    with moto.mock_aws():
        boto3.client("dynamodb").create_table(
            TableName="t", BillingMode="PAY_PER_REQUEST",
            KeySchema=[{"AttributeName": "PK", "KeyType": "HASH"}, {"AttributeName": "SK", "KeyType": "RANGE"}],
            AttributeDefinitions=[{"AttributeName": n, "AttributeType": "S"} for n in ("PK", "SK")])
        from core.repo import Repo
        repo = Repo("t")
        assert repo.get_library(GID) == {}
        repo.save_guild_config(GID, {"lounges": {"dev": "F1"}})
        assert _run(repo, FakeBot())["created"] == 9 and _run(repo, FakeBot())["same"] == 9
        assert len(repo.list_guild_configs()) == 1
        assert library.link_for(repo.get_library(GID), GID, {"id": 41})["category"] == "네트워크"


def test_tag_is_added_once_and_applied_to_existing_posts():
    repo, bot = _repo(), FakeBot()
    _run(repo, bot)
    assert all(c[4] == ["T9"] for c in bot.of("post"))  # 새 글에는 바로 붙인다
    cfg = repo.list_guild_configs()[0]
    cfg["loungeTags"] = {"dev": {"기술블로그": "T1"}}  # 태그가 생기기 전 상태
    bot = FakeBot()
    out = _run(repo, bot)
    forum, *threads = bot.of("edit_channel")
    assert [t["name"] for t in forum[2]["available_tags"]] == ["기술블로그", "공부자료"]
    assert forum[2]["available_tags"][0]["id"] == "T1"  # 기존 태그는 그대로
    new = cfg["loungeTags"]["dev"]["공부자료"]
    assert out["tagged"] == 9 and out["same"] == 9 and all(t[2]["applied_tags"] == [new] for t in threads)
    again = FakeBot()
    assert _run(repo, again)["tagged"] == 0 and again.calls == []
