"""직군 라운지 자동 피드와 [내 스크랩에 담기]"""
import datetime as dt
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

from channels import hub  # noqa: E402
from core import feed  # noqa: E402
from fakes import FakeBot, HubRepoFake  # noqa: E402

NOW = dt.datetime(2026, 12, 21, 0, 0, tzinfo=dt.timezone.utc)
RSS = """<?xml version="1.0"?><rss version="2.0"><channel><title>t</title>
<item><title>Kafka &amp; Redis 장애 대응기</title><link>https://blog.example/a</link>
<pubDate>Sun, 20 Dec 2026 01:00:00 GMT</pubDate><description><![CDATA[<p>트래픽이 몰릴 때</p>]]></description></item>
<item><title>오래된 글</title><link>https://blog.example/old</link><pubDate>Mon, 01 Dec 2026 01:00:00 GMT</pubDate></item>
</channel></rss>""".encode()
ATOM = """<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom"><title>d2</title>
<entry><title>JVM GC 튜닝</title><link rel="alternate" href="https://d2.example/gc"/>
<published>2026-12-19T09:00:00+09:00</published><summary>GC 로그 읽기</summary></entry></feed>""".encode()


def test_parse_rss_and_atom():
    r = feed.parse(RSS, "토스")
    assert r[0]["title"] == "Kafka & Redis 장애 대응기" and r[0]["excerpt"] == "트래픽이 몰릴 때" and r[0]["source"] == "토스"
    a = feed.parse(ATOM, "네이버")
    assert a[0]["url"] == "https://d2.example/gc" and a[0]["published"].year == 2026


def test_collect_keeps_fresh_and_survives_broken_feed(monkeypatch):
    monkeypatch.setattr(feed, "FEEDS", {"dev": [("A", "u1"), ("B", "u2"), ("C", "u3")]})

    def get(url):
        if url == "u2":
            raise TimeoutError()
        return RSS if url == "u1" else ATOM
    items = feed.collect("dev", NOW, get)
    assert [x["title"] for x in items] == ["Kafka & Redis 장애 대응기", "JVM GC 튜닝"]


def test_run_posts_once_with_summary_and_scrap_button(monkeypatch):
    monkeypatch.setattr(feed, "FEEDS", {"dev": [("토스", "u1")]})
    repo, bot = HubRepoFake(), FakeBot()
    cfg, _ = hub.setup_hub(bot, repo, "G", "BOT")
    ask = lambda prompt, spec: {"summary": ["캐시로 부하를 줄였다", "재시도 폭주를 막았다", "지표로 확인했다"],  # noqa: E731
                                "question": "캐시 스탬피드는 어떻게 막나요?"}
    assert feed.run(repo, bot, ask, NOW, get=lambda u: RSS)["posted"] == 1
    post = bot.of("post")[-1]
    assert post[1] == cfg["lounges"]["dev"] and post[4] == [cfg["loungeTags"]["dev"]["기술블로그"]]
    msg = post[3]
    assert "- 캐시로 부하를 줄였다" in msg["content"] and "캐시 스탬피드" in msg["content"]
    btn = msg["components"][0]["components"]
    iid = feed.item_id("https://blog.example/a")
    assert btn[0]["custom_id"] == f"feed:scrap:{iid}" and btn[1]["url"] == "https://blog.example/a"
    assert feed.run(repo, bot, ask, NOW, get=lambda u: RSS)["posted"] == 0  # 같은 글은 한 번만

    def boom(prompt, spec):
        raise RuntimeError("ai down")
    monkeypatch.setattr(feed, "FEEDS", {"dev": [("네이버", "u2")]})
    assert feed.run(repo, bot, boom, NOW, get=lambda u: ATOM)["posted"] == 1  # 요약이 실패해도 제목·링크는 올린다


class ScrapNotion:
    def __init__(self):
        self.made = []

    def create_page(self, db, props):
        self.made.append((db, props))
        return {"id": "p1", "url": "https://notion.so/p1"}


def test_scrap_button_creates_notion_page_once():
    repo = HubRepoFake()
    repo.save_feed_item("abc", "Kafka 장애 대응기", "https://blog.example/a", "토스")
    n = ScrapNotion()
    assert "먼저 `/시작`" not in feed.scrap_to_notion(repo, n, "42", "abc")  # 미가입: 스크랩설정 안내
    uid = repo.ensure_user("42")
    assert "/스크랩설정" in feed.scrap_to_notion(repo, n, "42", "abc")
    repo.users[uid]["notionScrapDbId"] = "SCRAP"
    out = feed.scrap_to_notion(repo, n, "42", "abc")
    assert "담았어요" in out and "50자" in out
    db, props = n.made[0]
    assert db == "SCRAP" and props["링크"] == {"url": "https://blog.example/a"}
    assert props["제목"]["title"][0]["text"]["content"] == "Kafka 장애 대응기"
    assert "이미 담은" in feed.scrap_to_notion(repo, n, "42", "abc") and len(n.made) == 1


def test_job_pick_in_hub_starts_welcome_and_deferred_job_edits_onboarding(monkeypatch):
    import json
    import test_discord_handler as td
    H = td.handler_module
    repo, bot = HubRepoFake(), FakeBot()
    cfg, _ = hub.setup_hub(bot, repo, "G", "BOT")
    monkeypatch.setattr(H, "_deps", {"repo": repo, "solvedac": None, "notion": None})
    jobs = []
    monkeypatch.setattr(H, "_invoke_async", lambda fn, p: jobs.append(p["deferred"]))
    payload = {"type": 3, "application_id": "app", "token": "t", "guild_id": "G",
               "member": {"nick": "현준", "user": {"id": "42"}}, "data": {"custom_id": "onb:job", "values": ["backend"]}}
    body = json.loads(H.handler(td._event(payload), td._Ctx())["body"])
    assert "내 미션방을 만드는 중" in json.dumps(body, ensure_ascii=False)
    assert jobs[0]["name"] == "welcome_member" and jobs[0]["display_name"] == "현준"
    edits = []
    monkeypatch.setattr(H, "_bot", lambda: bot)
    monkeypatch.setattr(H, "_edit_original", lambda app, tok, content: edits.append(content))
    H._run_deferred(jobs[0])
    uid = repo.links["42"]
    assert repo.users[uid]["myRoomId"] and "내 미션방 →" in json.dumps(edits[0], ensure_ascii=False)
    # 라운지 글의 [내 스크랩에 담기] 버튼은 '생각 중'으로 답하고 비동기 처리
    payload["data"] = {"custom_id": "feed:scrap:abc"}
    body = json.loads(H.handler(td._event(payload), td._Ctx())["body"])
    assert body["type"] == 5 and jobs[-1]["name"] == "feed_scrap" and jobs[-1]["item"] == "abc"


def test_english_edition_is_skipped(monkeypatch):
    monkeypatch.setattr(feed, "FEEDS", {"dev": [("당근", "u")]})
    row = lambda t, d: f"<item><title>{t}</title><link>https://b.example/{len(t)}</link><pubDate>Sun, 20 Dec 2026 01:00:00 GMT</pubDate><description>{d}</description></item>"  # noqa: E731
    xml = ("<rss><channel>" + row("How We Monitor Spark", "At Karrot we run") + row("Spark 관측하기", "당근에서는")
           + row("Kafka Deep Dive", "카프카를 깊게 봅니다") + "</channel></rss>").encode()
    assert {x["title"] for x in feed.collect("dev", NOW, lambda u: xml)} == {"Spark 관측하기", "Kafka Deep Dive"}


def test_fetch_retries_only_temporary_errors(monkeypatch, capsys):
    import io
    import urllib.error
    import pytest
    calls, codes = [], []

    def urlopen(req, timeout):
        calls.append(1)
        if codes:
            raise urllib.error.HTTPError(req.full_url, codes.pop(0), "x", {}, None)
        return io.BytesIO(RSS)
    monkeypatch.setattr(feed.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(feed, "RETRY_WAIT", 0)
    codes[:] = [503]
    assert feed.fetch("https://b.example/f") == RSS and len(calls) == 2
    calls.clear()
    codes[:] = [403]
    with pytest.raises(urllib.error.HTTPError):
        feed.fetch("https://b.example/f")
    assert len(calls) == 1  # 거절은 다시 두드리지 않는다
    codes[:] = [403]
    monkeypatch.setattr(feed, "FEEDS", {"dev": [("A", "https://b.example/f")]})
    assert feed.collect("dev", NOW) == [] and "HTTPError 403" in capsys.readouterr().out
