"""노션 지원 현황 연동"""
import datetime as dt
import importlib.util
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

from core import applications as ap  # noqa: E402
from channels.discord import message_text  # noqa: E402
from core.commands import handle_command  # noqa: E402
from core.notion import database_id_from  # noqa: E402
from fakes import TenancyFake  # noqa: E402

D = dt.date(2026, 12, 21)  # 월요일


def page(pid, company, stage="서류", deadline=None, submitted=False, created="2026-12-15T01:00:00.000Z", role=""):
    return {"id": pid, "url": f"https://notion.so/{pid}", "created_time": created, "properties": {
        "이름": {"type": "title", "title": [{"plain_text": company}]},
        "상태": {"type": "status", "status": {"name": stage}},
        "마감일": {"type": "date", "date": {"start": deadline} if deadline else None},
        "제출 여부": {"type": "checkbox", "checkbox": submitted},
        "직무명": {"type": "rich_text", "rich_text": [{"plain_text": role}]},
    }}


class Notion:
    def __init__(self, pages):
        self.pages = pages
        self.made = []

    def get_database(self, db):
        return {"id": db, "parent": {"type": "page_id", "page_id": "PARENT"}}

    def create_database(self, parent, title, props):
        self.made.append((parent, title, sorted(props)))
        return {"id": "scrap-db", "url": "https://notion.so/scrap"}

    def query_all(self, db):
        return self.pages


PAGES = [
    page("p1", "토스", deadline="2026-12-21", role="백엔드"),          # D-day 미제출 -> 미션
    page("p2", "카카오", deadline="2026-12-22"),                        # D-1 미제출 -> 미션
    page("p3", "네이버", deadline="2026-12-24"),                        # D-3 -> 브리핑만
    page("p4", "아이티아이즈", stage="면접", submitted=True),
    page("p5", "교보문고", stage="코테", submitted=True),
    page("p6", "메리츠", submitted=True),                               # 서류 진행 중
    page("p7", "옛날회사", deadline="2026-12-18"),                      # 마감 지남 미제출
]


def test_parse_and_db_id():
    a = ap.parse_page(PAGES[0])
    assert a["company"] == "토스" and a["deadline"] == D and not a["submitted"] and a["role"] == "백엔드"
    assert a["created"] == dt.date(2026, 12, 15)
    url = "https://www.notion.so/3aadf3e0b44580b0b400cacaedaee22c?v=abc"
    assert database_id_from(url) == "3aadf3e0-b445-80b0-b400-cacaedaee22c"
    assert database_id_from("아무거나") is None


def test_only_d1_and_dday_become_missions_and_rest_is_briefing():
    apps = [ap.parse_page(p) for p in PAGES]
    items = ap.deadline_items(apps, D)
    assert [i["company"] for i in items] == ["토스", "카카오"]
    assert all(i["title"] == "지원서 제출" for i in items)  # 채널에는 회사 이름을 보이지 않는다
    notes = ap.briefing(apps, D)
    assert notes == ["📮 마감 임박 1곳 (D-3) · 🎤 면접 1곳 · 💻 코테 1곳 · ⚠️ 마감 지난 미제출 1곳 · 자세히는 `/지원`"]
    assert not any(c in notes[0] for c in ("네이버", "아이티아이즈", "교보문고", "옛날회사"))
    assert ap.item_meta(items[0], D) == "📮 지원 · D-day"


def test_refresh_marks_submitted_and_daily_goal():
    apps = [ap.parse_page(p) for p in PAGES]
    items = ap.deadline_items(apps, D) + ap.daily_goal_item(1)
    assert ap.refresh_items(items, apps, D, "t") == 0
    assert items[2]["progress"] == 0
    # 노션에서 토스 제출 체크 + 오늘 새로 지원 1건
    pages = [page("p1", "토스", deadline="2026-12-21", submitted=True, created="2026-12-21T03:00:00.000Z")] + PAGES[1:]
    apps2 = [ap.parse_page(p) for p in pages]
    assert ap.refresh_items(items, apps2, D, "t") == 2
    assert [i["status"] for i in items] == ["done", "todo", "done"]
    # 완료를 되돌리지 않는다
    assert ap.refresh_items(items, apps, D, "t") == 0 and items[0]["status"] == "done"


def test_status_text_has_stages_and_rate():
    apps = [ap.parse_page(p) for p in PAGES]
    text = ap.status_text(apps, D)
    assert "토스 (백엔드) · D-day" in text and "🎤 면접** · 아이티아이즈" in text
    assert "서류 통과율 67% (2/3)" in text


class Repo(TenancyFake):
    def __init__(self, mission=None):
        self.profile = {"userId": "u1", "discordId": "42", "baseLevel": 13}
        self.mission = mission
        self.saved_items = self.saved_notes = None

    def find_user_id_by_discord(self, d):
        return "u1"

    def get_profile(self, uid):
        return self.profile

    def set_apply_settings(self, uid, db, goal):
        if db is not None:
            self.profile["notionApplyDbId"] = db
        if goal is not None:
            self.profile["applyDailyGoal"] = goal

    def get_mission(self, uid, day):
        return self.mission

    def update_mission_items(self, uid, day, items):
        self.saved_items = items

    def set_mission_notes(self, uid, day, notes):
        self.saved_notes = notes


def test_settings_and_status_commands(monkeypatch):
    repo, notion = Repo(), Notion(PAGES)
    assert "연결되지 않았어요" in handle_command("지원", "42", {}, repo, notion=notion)
    assert "주소를 확인" in handle_command("지원설정", "42", {"db주소": "x"}, repo, notion=notion)
    out = handle_command("지원설정", "42", {"db주소": "3aadf3e0b44580b0b400cacaedaee22c", "하루목표": 9},
                         repo, notion=notion)
    assert "7건 확인" in out and "**5곳**" in out  # 목표는 최대 5
    assert repo.profile["notionApplyDbId"] == "3aadf3e0-b445-80b0-b400-cacaedaee22c"

    from core import mission as m
    monkeypatch.setattr(m, "today_kst", lambda: D)
    items = ap.deadline_items([ap.parse_page(p) for p in PAGES], D)
    repo.mission = {"items": items, "notes": []}
    notion.pages = [page("p1", "토스", deadline="2026-12-21", submitted=True)] + PAGES[1:]
    out = handle_command("지원", "42", {}, repo, notion=notion)
    assert "오늘 미션 1개를 완료로" in out and repo.saved_items[0]["status"] == "done"
    assert repo.saved_notes and "마감 임박 1곳 (D-3)" in repo.saved_notes[0]


def test_not_shared_db_gives_connect_hint():
    from core.notion import NotionError

    class Closed:
        def query_all(self, db):
            raise NotionError("not_shared")
    out = handle_command("지원설정", "42", {"db주소": "3aadf3e0b44580b0b400cacaedaee22c"}, Repo(), notion=Closed())
    assert "연결" in out and "통합" in out


def test_morning_adds_apply_items_and_notes(monkeypatch):
    spec = importlib.util.spec_from_file_location("sched2", os.path.join(ROOT, "functions", "scheduler_jobs", "handler.py"))
    sched = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sched)
    monkeypatch.setattr(sched, "today_kst", lambda: D)

    class R(TenancyFake):
        saved = None

        def list_profiles(self):
            return [{"userId": "u1", "discordId": "1", "bojHandle": "a", "baseLevel": 13,
                     "notionApplyDbId": "db", "applyDailyGoal": 1}]

        def get_mission(self, uid, day):
            return None

        def save_mission(self, uid, day, items, notes=None):
            self.saved = (items, notes)

        def set_mission_message(self, *a):
            pass

    class C:
        def random_problem(self, q):
            return {"id": 1, "title": "t", "level": 8}

    posts = []
    r = R()
    sched.morning(r, C(), "https://hook", send=lambda u, p: posts.append(p) or "M", interview_questions=[],
                  notion=Notion(PAGES))
    items, notes = r.saved
    assert [i["title"] for i in items if i["type"] == "apply"] == ["지원서 제출", "지원서 제출"]
    # 1일1지원 습관이 켜져 있으면 /지원설정의 하루 목표 항목은 겹치니 빠진다
    assert [i["kind"] for i in items if i["type"] == "habit"] == ["wake", "apply", "exercise", "scrap"]
    content = message_text(posts[0])
    assert "📮 마감 임박 1곳 (D-3)" in content and "📮 지원 · D-day" in content
    assert "토스" not in content and "아이티아이즈" not in content  # 스터디 채널에 회사 이름 노출 금지
    # 진행 바는 전체 개수 기준 (면접 항목 때문에 개수가 덮어써지던 버그 회귀 방지)
    assert f"**0/{len(items)}**" in content


def test_progress_count_not_overwritten_by_interview_row():
    from channels.discord import message_text, mission_message
    from core.mission import mission_view
    items = [{"type": "algorithm", "id": 1, "title": "a", "level": 8, "status": "done"},
             {"type": "interview", "track": "cs_basic", "title": "q", "status": "todo"}]
    v = mission_view("1", D, items)
    assert v["done"] == 1 and v["total"] == 2 and "**1/2**" in message_text(mission_message(v))


def test_remind_shows_apply_row_with_notion_link():
    from core.daily import remind_view
    items = ap.deadline_items([ap.parse_page(p) for p in PAGES], D)
    v = remind_view("1", items, 2)
    assert v["rows"][0]["url"] == "https://notion.so/p1" and "📮" in v["rows"][0]["meta"]
