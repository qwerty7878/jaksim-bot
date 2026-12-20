"""노션 기사 스크랩 자동 체크 · 백필 메일이 오늘 1일1지원으로 세지지 않는지"""
import datetime as dt
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

from core import applications as ap  # noqa: E402
from core import scrap  # noqa: E402
from core.commands import handle_command  # noqa: E402
from core.mission import build_mission, mission_view  # noqa: E402
from fakes import HubRepoFake  # noqa: E402

D = dt.date(2026, 12, 21)
LONG = "이 기사는 반도체 수출이 석 달 연속 늘었다는 내용이다. 백엔드 개발자로서 데이터센터 투자와 연결해 보면 클라우드 비용이 오를 수 있겠다."


def spage(pid, title, created, url=None):
    props = {"제목": {"type": "title", "title": [{"plain_text": title}]},
             "링크": {"type": "url", "url": url}}
    return {"id": pid, "url": f"https://notion.so/{pid}", "created_time": created, "properties": props}


def para(text):
    return {"type": "paragraph", "paragraph": {"rich_text": [{"plain_text": text}]}}


class SNotion:
    def __init__(self, pages, blocks):
        self.pages, self.blocks, self.queries = pages, blocks, []

    def query_all(self, db, body=None):
        self.queries.append(body)
        return self.pages

    def children(self, pid):
        return self.blocks.get(pid, [])


def test_page_rules():
    n = SNotion([], {"a": [para(LONG)], "b": [para("짧음")],
                     "c": [{"type": "bookmark", "bookmark": {"url": "https://news.example/1"}}, para(LONG)],
                     "d": [para("https://news.example/2 " + "링크만" * 3)]})
    assert scrap.check_page(n, spage("a", "반도체 수출", "", url="https://news.example/a")) == (True, "반도체 수출")
    assert scrap.check_page(n, spage("a", "", ""))[1] == "제목이 비어 있어요"
    assert scrap.check_page(n, spage("a", "링크 없음", ""))[1] == "기사 링크가 없어요"
    assert "50자" in scrap.check_page(n, spage("b", "짧은 글", "", url="https://x"))[1]
    assert scrap.check_page(n, spage("c", "북마크", ""))[0]            # 북마크 블록도 링크로 인정
    assert not scrap.check_page(n, spage("d", "링크만 붙여넣기", ""))[0]  # 링크 글자는 자기 글로 안 센다


def test_only_today_kst_pages_count():
    pages = [spage("old", "어제 밤", "2026-12-20T14:30:00.000Z", url="https://x"),   # 12-20 23:30 KST
             spage("new", "오늘 새벽", "2026-12-20T15:10:00.000Z", url="https://x")]  # 12-21 00:10 KST
    n = SNotion(pages, {"old": [para(LONG)], "new": [para(LONG)]})
    assert [p["id"] for p in scrap.todays_pages(n, "db", D)] == ["new"]
    assert n.queries[0]["filter"]["created_time"]["on_or_after"] == "2026-12-21T00:00:00+09:00"


def test_sync_scrap_marks_habit_and_mission_shows_auto():
    repo = HubRepoFake()
    uid = repo.ensure_user("42")
    repo.users[uid].update(notionScrapDbId="db", job="backend", settings={"habits": ["scrap"], "counts": {
        "algo": 0, "sql": 0, "personality": 0, "cs_basic": 0, "cs_advanced": 0}})
    profile = repo.get_profile(uid)
    items = build_mission(None, profile, D, [], [])
    assert items[0]["verifier"] == "notion_or_proof"
    assert "노션 스크랩 자동" in mission_view("42", D, items)["rows"][0]["meta"]
    repo.missions[(uid, D)] = {"items": items}
    short = SNotion([spage("p", "기사", "2026-12-21T03:00:00.000Z", url="https://x")], {"p": [para("짧아요")]})
    assert scrap.sync_scrap(repo, short, profile, D, "t")["newly"] == 0
    good = SNotion([spage("p", "기사", "2026-12-21T03:00:00.000Z", url="https://x")], {"p": [para(LONG)]})
    assert scrap.sync_scrap(repo, good, profile, D, "t") == {"newly": 1, "reason": None}
    assert items[0]["status"] == "done" and items[0]["proof"]["source"] == "notion"
    assert scrap.sync_scrap(repo, good, profile, D, "t")["newly"] == 0  # 이미 완료면 다시 읽지 않는다


def test_scrap_settings_command_creates_db_next_to_apply_db():
    from test_applications import Notion
    repo = HubRepoFake()
    assert "먼저 `/시작`" in handle_command("스크랩설정", "42", {}, repo, notion=Notion([]))
    uid = repo.ensure_user("42")
    assert "지원설정" in handle_command("스크랩설정", "42", {}, repo, notion=Notion([]))
    repo.users[uid]["notionApplyDbId"] = "apply"
    n = Notion([])
    out = handle_command("스크랩설정", "42", {}, repo, notion=n)
    assert "만들었어요" in out and repo.users[uid]["notionScrapDbId"] == "scrap-db"
    assert n.made == [("PARENT", "📰 기사 스크랩", ["링크", "분야", "제목"])]
    out = handle_command("스크랩설정", "42", {"db주소": "https://notion.so/x/1234567890abcdef1234567890abcdef"}, repo, notion=n)
    assert "연결했어요" in out and repo.users[uid]["notionScrapDbId"] == "12345678-90ab-cdef-1234-567890abcdef"


def test_backfilled_apply_counts_on_its_own_day():
    from test_applications import page
    old = ap.parse_page(page("p1", "토스", submitted=True, created="2026-12-21T02:00:00.000Z"))
    old["applied"] = dt.date(2026, 12, 8)  # 2주 전 메일을 오늘 기록
    assert ap.submitted_today([old], D) == 0
    new = ap.parse_page(page("p2", "당근", submitted=True, created="2026-12-21T02:00:00.000Z"))
    assert ap.submitted_today([old, new], D) == 1  # 지원일이 없으면 만든 날 기준 (손으로 쓴 페이지)


def test_mail_event_writes_applied_date():
    from test_mail import WNotion
    n = WNotion([])
    ev = {"kind": "applied", "company": "토스", "role": "백엔드", "stage": "서류"}
    ap.apply_mail_event(n, "db", [], ev, "2026-12-08T01:00:00Z", with_applied=True)
    assert n.created[0]["지원일"] == {"date": {"start": "2026-12-08"}}
    ap.apply_mail_event(n, "db", [], {**ev, "company": "당근"}, "2026-12-08T01:00:00Z")
    assert "지원일" not in n.created[1]  # 속성을 아직 못 만든 DB에는 넣지 않는다
