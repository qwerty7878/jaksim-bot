"""노션 '기사 스크랩' DB로 기사 스크랩 습관 자동 체크. 채널과 무관.

흐름
  - /지원설정으로 지원 현황 DB를 연결하면, 같은 노션 페이지 안에 '📰 기사 스크랩' DB를 봇이 만들어 둔다
    (그 페이지는 이미 봇 통합에 연결돼 있으니 사용자가 따로 할 일이 없다). /스크랩설정으로 다시 만들거나 기존 DB를 연결할 수 있다.
  - 사용자는 그 DB에 새 페이지를 만들고 기사 링크와 자기 요약·생각을 적는다.
  - 밤 리마인드 · 자정 판정 · /확인 때 '오늘(한국 시간) 만든 페이지'를 읽어 아래 조건이면 스크랩 습관을 완료로 바꾼다.
인정 조건 (복붙만 해 둔 페이지는 빼기 위해)
  - 제목이 있고, 기사 링크가 있다 (링크 속성 · 본문 링크 · 북마크 중 하나)
  - 링크를 뺀 본문 글자가 MIN_OWN_TEXT자 이상 (요약이든 느낀 점이든 자기 글)
"""

import datetime as dt
import re

KST = dt.timezone(dt.timedelta(hours=9))
DB_TITLE = "📰 기사 스크랩"
PROPS = {"title": "제목", "url": "링크", "field": "분야"}
FIELDS = ["IT·개발", "산업·기업", "경제", "채용·HR", "기타"]
MIN_OWN_TEXT = 50
MAX_CHECK = 3  # 하루에 확인할 페이지 수 (노션 호출을 아끼기 위해)
URL_RE = re.compile(r"https?://\S+")


def schema() -> dict:
    return {PROPS["title"]: {"title": {}},
            PROPS["url"]: {"url": {}},
            PROPS["field"]: {"select": {"options": [{"name": f} for f in FIELDS]}}}


def create_db(notion, apply_db_id: str) -> dict:
    """지원 현황 DB와 같은 페이지 안에 스크랩 DB를 만든다. 반환: {"id", "url"}"""
    from core.notion import NotionError
    parent = (notion.get_database(apply_db_id).get("parent") or {})
    if parent.get("type") != "page_id":
        raise NotionError("no_parent_page", "지원 현황 DB가 페이지 안에 있지 않아요")
    db = notion.create_database(parent["page_id"], DB_TITLE, schema())
    return {"id": db["id"], "url": db.get("url")}


def _kst_date(value: str | None) -> dt.date | None:
    if not value:
        return None
    return dt.datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(KST).date()


def todays_pages(notion, db: str, day: dt.date) -> list[dict]:
    start = dt.datetime.combine(day, dt.time(0), KST).isoformat()
    pages = notion.query_all(db, {"filter": {"timestamp": "created_time", "created_time": {"on_or_after": start}},
                                  "sorts": [{"timestamp": "created_time", "direction": "ascending"}]})
    return [p for p in pages if _kst_date(p.get("created_time")) == day]


def check_page(notion, page: dict) -> tuple[bool, str]:
    """(인정 여부, 이유)"""
    from core.notion import block_text, prop_value
    title = (prop_value(page, PROPS["title"]) or "").strip()
    if not title:
        return False, "제목이 비어 있어요"
    links = [prop_value(page, PROPS["url"])] if prop_value(page, PROPS["url"]) else []
    own = 0
    for b in notion.children(page["id"]):
        t = b.get("type")
        if (b.get(t) or {}).get("url"):  # 북마크 · 링크 미리보기 · 임베드
            links.append(b[t]["url"])
        text = block_text(b)
        links += URL_RE.findall(text)
        own += len(re.sub(r"\s+", "", URL_RE.sub("", text)))
    if not links:
        return False, "기사 링크가 없어요"
    if own < MIN_OWN_TEXT:
        return False, f"요약·생각이 {own}자예요 ({MIN_OWN_TEXT}자 이상 써 주세요)"
    return True, title


def verify_today(notion, db: str, day: dt.date) -> dict:
    """반환: {"ok": bool, "title"?, "url"?, "reason"?} — 인정되는 첫 페이지, 없으면 마지막 이유"""
    reason = "오늘 만든 스크랩 페이지가 없어요"
    for page in todays_pages(notion, db, day)[:MAX_CHECK]:
        ok, why = check_page(notion, page)
        if ok:
            return {"ok": True, "title": why, "url": page.get("url")}
        reason = why
    return {"ok": False, "reason": reason}


def scrap_item(items: list[dict]) -> dict | None:
    return next((it for it in items if it.get("status") != "done"
                 and ((it.get("type") == "habit" and it.get("kind") == "scrap") or it.get("type") == "scrap")), None)


def sync_scrap(repo, notion, profile: dict, day: dt.date, now_iso: str) -> dict:
    """반환: {"newly": 0|1, "reason": 확인했는데 인정 안 된 이유 또는 None}"""
    db = profile.get("notionScrapDbId")
    if not db or notion is None:
        return {"newly": 0, "reason": None}
    mission = repo.get_mission(profile["userId"], day)
    item = scrap_item((mission or {}).get("items") or [])
    if not item:
        return {"newly": 0, "reason": None}
    res = verify_today(notion, db, day)
    if not res["ok"]:
        return {"newly": 0, "reason": res["reason"]}
    index = next(i for i, it in enumerate(mission["items"]) if it is item)
    fields = {"status": "done", "doneAt": now_iso, "proof": {"source": "notion", "title": res["title"][:100]}}
    if not repo.set_mission_item(profile["userId"], day, index, item.get("id"), fields):
        return {"newly": 0, "reason": None}  # 그 사이 미션이 다시 만들어짐
    item.update(fields)
    return {"newly": 1, "reason": None}
