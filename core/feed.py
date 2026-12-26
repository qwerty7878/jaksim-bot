"""직군 라운지 자동 피드: 기업 기술 블로그 새 글 -> AI 세 줄 요약 + 면접 질문 -> 라운지 포럼 글 + [내 스크랩에 담기].

원문은 옮기지 않는다: 제목·링크와, 피드가 공개한 짧은 소개를 바탕으로 AI가 새로 쓴 요약만 올린다.
피드 주소는 2026-12-26에 살아 있는 것을 확인했다 (네이버 D2는 확인하지 못해 뺐고, 우아한형제들은 AWS 접속을 403으로 막아 뺐다).
"""

import datetime as dt
import hashlib
import html
import re
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET

FEEDS = {
    "dev": [
        ("토스", "https://toss.tech/rss.xml"),
        ("카카오", "https://tech.kakao.com/feed/"),
        ("당근", "https://medium.com/feed/daangn"),
        ("무신사", "https://medium.com/feed/musinsa-tech"),
        ("여기어때", "https://techblog.gccompany.co.kr/feed"),
        ("요기요", "https://techblog.yogiyo.co.kr/feed"),
    ],
}
MAX_POSTS_PER_DAY = 3
FRESH_DAYS = 3
RETRY_WAIT = 2  # 초
UA = "Mozilla/5.0 (compatible; jaksim-bot/0.3; +https://github.com/qwerty7878/jaksim-bot)"
SPEC = {"summary": "array", "question": "string"}
ATOM = "{http://www.w3.org/2005/Atom}"


def item_id(url: str) -> str:
    return hashlib.sha1(url.encode()).hexdigest()[:16]


def _text(s: str | None, limit: int = 1200) -> str:
    s = re.sub(r"<[^>]+>", " ", html.unescape(s or ""))
    return re.sub(r"\s+", " ", s).strip()[:limit]


def _date(s: str | None) -> dt.datetime | None:
    if not s:
        return None
    from email.utils import parsedate_to_datetime
    try:
        d = parsedate_to_datetime(s)
    except (TypeError, ValueError):
        try:
            d = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
        except ValueError:
            return None
    return d if d.tzinfo else d.replace(tzinfo=dt.timezone.utc)


def parse(xml: bytes, source: str) -> list[dict]:
    """RSS 2.0 · Atom 둘 다. [{source, title, url, published, excerpt}]"""
    root = ET.fromstring(xml)
    out = []
    for it in root.iter("item"):
        out.append({"title": _text(it.findtext("title"), 150), "url": (it.findtext("link") or "").strip(),
                    "published": _date(it.findtext("pubDate")),
                    "excerpt": _text(it.findtext("description") or it.findtext("{http://purl.org/rss/1.0/modules/content/}encoded"))})
    for e in root.iter(f"{ATOM}entry"):
        link = next((l.get("href") for l in e.findall(f"{ATOM}link") if l.get("rel") in (None, "alternate")), "")
        out.append({"title": _text(e.findtext(f"{ATOM}title"), 150), "url": (link or "").strip(),
                    "published": _date(e.findtext(f"{ATOM}published") or e.findtext(f"{ATOM}updated")),
                    "excerpt": _text(e.findtext(f"{ATOM}summary") or e.findtext(f"{ATOM}content"))})
    return [{**x, "source": source} for x in out if x["title"] and x["url"].startswith("http")]


def fetch(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/rss+xml, application/xml"})
    try:
        with urllib.request.urlopen(req, timeout=8) as res:
            return res.read()
    except urllib.error.HTTPError as e:
        if e.code != 429 and e.code < 500:  # 403 같은 거절은 다시 두드리지 않는다
            raise
    time.sleep(RETRY_WAIT)  # 일시 오류만 한 번 더
    with urllib.request.urlopen(req, timeout=8) as res:
        return res.read()


def error_label(e: Exception) -> str:
    """로그용: 'HTTPError 403' 처럼 원인을 알 수 있게 (주소는 남기지 않는다)"""
    return f"{type(e).__name__} {e.code}" if isinstance(e, urllib.error.HTTPError) else type(e).__name__


def is_korean(item: dict) -> bool:
    """제목과 소개에 한글이 하나라도 있으면 한국어 글. 당근처럼 같은 글의 영어판을 따로 내는 곳이 있어 영어판을 뺀다"""
    return bool(re.search(r"[가-힣]", item["title"] + item["excerpt"]))


def collect(family: str, now: dt.datetime, get=fetch) -> list[dict]:
    """최근 FRESH_DAYS일 안의 글, 새것부터. 피드 하나가 실패해도 나머지는 읽는다"""
    items = []
    for source, url in FEEDS.get(family, []):
        try:
            items += parse(get(url), source)
        except Exception as e:
            print({"level": "warn", "feed": source, "error": error_label(e)})
    fresh = [x for x in items if x["published"] and (now - x["published"]).days < FRESH_DAYS and is_korean(x)]
    return sorted(fresh, key=lambda x: x["published"], reverse=True)


def prompt(item: dict) -> str:
    return f"""너는 신입 개발자 취업 스터디의 운영자다. 아래 기술 블로그 글을 취준생이 1분 안에 이해하도록 정리하라.
원문 문장을 그대로 옮기지 말고 너의 말로 쓴다. 한국어로 답하라.
- summary: 핵심 3줄 (각 60자 이내, 무엇을·왜·어떻게)
- question: 이 글을 읽은 지원자에게 기술 면접관이 물을 만한 질문 1개

[회사] {item['source']}
[제목] {item['title']}
[소개] {item['excerpt'] or '(없음)'}"""


def post_message(item: dict, ai: dict | None, iid: str) -> dict:
    lines = [f"**{item['source']}** · [{item['title']}](<{item['url']}>)"]
    if ai and ai.get("summary"):
        lines += [f"- {s}" for s in ai["summary"][:3]]
    if ai and ai.get("question"):
        lines += ["", f"🎤 **면접에서 이렇게 물을 수 있어요**: {ai['question']}"]
    lines.append("-# 읽고 생각을 남기면 기사 스크랩 습관이 체크돼요 · 의견은 이 글의 댓글로")
    return {"content": "\n".join(lines)[:1990], "allowed_mentions": {"parse": []},
            "components": [{"type": 1, "components": [
                {"type": 2, "style": 1, "custom_id": f"feed:scrap:{iid}", "label": "내 스크랩에 담기",
                 "emoji": {"name": "📰"}},
                {"type": 2, "style": 5, "url": item["url"], "label": "원문 읽기"}]}]}


def run(repo, bot, ask, now: dt.datetime | None = None, get=fetch) -> dict:
    """허브마다 열린 라운지에 새 글을 올린다 (하루 최대 MAX_POSTS_PER_DAY개, 같은 글은 한 번만)"""
    now = now or dt.datetime.now(dt.timezone.utc)
    posted = 0
    cache: dict = {}
    for cfg in repo.list_guild_configs():
        for fam, forum_id in (cfg.get("lounges") or {}).items():
            if fam not in cache:
                cache[fam] = collect(fam, now, get)
            count = 0
            for item in cache[fam]:
                if count >= MAX_POSTS_PER_DAY:
                    break
                iid = item_id(item["url"])
                if not repo.claim_once(f"feed#{cfg['guildId']}#{iid}", ttl_days=60):
                    continue
                ai = None
                try:
                    ai = ask(prompt(item), spec=SPEC)
                except Exception as e:  # 요약이 실패해도 제목·링크는 올린다
                    print({"level": "warn", "feed_ai": type(e).__name__})
                repo.save_feed_item(iid, item["title"], item["url"], item["source"])
                tag = (cfg.get("loungeTags") or {}).get(fam, {}).get("기술블로그")
                try:
                    bot.start_forum_post(forum_id, f"📰 {item['title']}"[:100], post_message(item, ai, iid),
                                         [tag] if tag else [])
                    count += 1
                except Exception as e:
                    repo.release(f"feed#{cfg['guildId']}#{iid}")
                    print({"level": "warn", "feed_post": repr(e)})
            posted += count
    print({"level": "info", "feed_posted": posted})
    return {"job": "feed", "posted": posted}


def scrap_to_notion(repo, notion, discord_id: str, iid: str) -> str:
    """[내 스크랩에 담기]: 내 노션 기사 스크랩 DB에 제목·링크를 채운 페이지를 만든다"""
    from core.notion import NotionError
    from core.scrap import MIN_OWN_TEXT, PROPS
    uid = repo.find_user_id_by_discord(discord_id)
    profile = repo.get_profile(uid) if uid else None
    if not profile or not profile.get("notionScrapDbId"):
        return "먼저 `/스크랩설정`으로 노션 기사 스크랩 DB를 만들어 주세요. (지원 현황 DB 옆에 자동으로 생겨요)"
    if notion is None:
        return "봇에 노션 연결이 아직 설정되지 않았어요. 운영자에게 알려 주세요."
    item = repo.get_feed_item(iid)
    if not item:
        return "글 정보를 찾지 못했어요. 원문 링크를 직접 스크랩 DB에 넣어 주세요."
    if not repo.claim_once(f"feedscrap#{uid}#{iid}", ttl_days=60):
        return "이미 담은 글이에요. 노션 기사 스크랩 DB에서 확인해 주세요."
    try:
        page = notion.create_page(profile["notionScrapDbId"], {
            PROPS["title"]: {"title": [{"text": {"content": item["title"][:100]}}]},
            PROPS["url"]: {"url": item["url"]},
            PROPS["field"]: {"select": {"name": "IT·개발"}}})
    except NotionError as e:
        repo.release(f"feedscrap#{uid}#{iid}")
        if e.code in ("not_shared", "forbidden"):
            return "노션 스크랩 DB에 쓸 수 없어요. `/스크랩설정`을 다시 실행해 주세요."
        return f"노션에 담지 못했어요 ({e.code}). 잠시 후 다시 눌러 주세요."
    return (f"📰 담았어요 → [노션에서 열기](<{page.get('url')}>)\n"
            f"본문에 **요약이나 내 생각을 {MIN_OWN_TEXT}자 이상** 쓰면 오늘 기사 스크랩이 자동 체크돼요 (`/확인`으로 바로 반영).")
