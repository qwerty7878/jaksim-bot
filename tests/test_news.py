"""📰-취업정보 자동 기사: 고르기, 하루 한 번, 본문을 싣지 않는지"""
import datetime as dt

from channels import hub
from core import feed, news
from fakes import FakeBot, HubRepoFake

NOW = dt.datetime(2026, 12, 26, 22, 40, tzinfo=dt.timezone.utc)  # 한국 시간 12/27 07:40


def rss(name, n, hours=1):
    when = (NOW - dt.timedelta(hours=hours)).strftime("%a, %d %b %Y %H:%M:%S GMT")
    return ("<rss><channel>" + "".join(
        f"<item><title>{name} 기사 {i}</title><link>https://{name}.example/{i}</link><pubDate>{when}</pubDate>"
        f"<description>본문비밀 {i}</description></item>" for i in range(n)) + "</channel></rss>").encode()


def setup(monkeypatch):
    monkeypatch.setattr(news, "FEEDS", [("A", "a"), ("B", "b"), ("C", "c")])
    repo, bot = HubRepoFake(), FakeBot()
    cfg, _ = hub.setup_hub(bot, repo, "G", "BOT")

    def get(url):
        if url == "c":
            raise TimeoutError()
        return rss(url, 4)
    return repo, bot, cfg, get


def test_posts_one_digest_per_day_without_article_text(monkeypatch):
    repo, bot, cfg, get = setup(monkeypatch)
    prompts = []

    def ask(p, spec):
        prompts.append(p)
        return {"picks": ["2", "1", 99], "questions": ["왜 중요할까요?", "우리 서비스라면?", "x"]}
    assert news.run(repo, bot, ask, NOW, get) == 1
    _, forum, title, msg, tags, _ = bot.of("post")[-1]
    assert forum == cfg["jobsForumId"] and tags == [cfg["jobsTags"]["기사"]] and title == "📰 12/27 (일) 오늘의 기사 3개"
    text = msg["content"]
    assert text.index("b 기사 0") < text.index("a 기사 0") and "💭 왜 중요할까요?" in text  # 언론사를 번갈아 넣은 목록의 2번, 1번
    assert "본문비밀" not in text and "본문비밀" not in prompts[0]
    ids = [b["custom_id"] for b in msg["components"][0]["components"]]
    assert ids[0] == "feed:scrap:" + feed.item_id("https://b.example/0") and len(ids) == 3
    assert repo.get_feed_item(ids[0].split(":")[-1])["url"] == "https://b.example/0"
    assert news.run(repo, bot, ask, NOW, get) == 0 and len(prompts) == 1  # 같은 날 다시 불러도 한 번만
    assert news.run(repo, bot, ask, NOW + dt.timedelta(hours=24), get) == 1  # 다음 날은 이미 올린 기사를 빼고
    assert not set(ids) & {b["custom_id"] for b in bot.of("post")[-1][3]["components"][0]["components"]}


def test_ai_failure_still_posts_and_post_failure_can_retry(monkeypatch):
    repo, bot, _, get = setup(monkeypatch)

    def boom(p, spec):
        raise RuntimeError("ai down")
    real = bot.start_forum_post
    monkeypatch.setattr(bot, "start_forum_post", boom)
    assert news.run(repo, bot, boom, NOW, get) == 0
    monkeypatch.setattr(bot, "start_forum_post", real)
    assert news.run(repo, bot, boom, NOW, get) == 1 and "💭" not in bot.of("post")[-1][3]["content"]


def test_old_articles_are_skipped(monkeypatch):
    repo, bot, _, _ = setup(monkeypatch)
    assert news.run(repo, bot, None, NOW, lambda u: rss(u, 2, hours=30)) == 0 and not bot.of("post")


def test_brackets_in_title_do_not_break_link():
    text = news.post_message([{"title": "[단독] *속보*", "url": "https://a.example/1", "source": "A", "question": ""}])["content"]
    assert "[\\[단독\\] \\*속보\\*](<https://a.example/1>)" in text


def test_feed_job_runs_lounge_even_if_news_fails(monkeypatch):
    import importlib.util
    import os
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    spec = importlib.util.spec_from_file_location("sched_news", os.path.join(root, "functions", "scheduler_jobs", "handler.py"))
    sched = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sched)
    from channels import discord_bot
    from core import repo as repo_mod, review
    monkeypatch.setattr(repo_mod, "Repo", HubRepoFake)
    monkeypatch.setattr(discord_bot, "BotClient", FakeBot)
    seen = []
    monkeypatch.setattr(review, "ask_ai", lambda p, spec=None, deadline=None: seen.append(deadline) or {})

    def lounge(repo, bot, ask):
        ask("p", spec={})
        return {"job": "feed", "posted": 2}
    monkeypatch.setattr(feed, "run", lounge)
    monkeypatch.setattr(news, "run", lambda *a: 1 / 0)
    assert sched.handler({"job": "feed"}, None) == {"job": "feed", "posted": 2, "news": 0} and seen == [24]
