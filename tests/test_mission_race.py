"""미션 항목 저장이 겹칠 때: 한 작업이 미션을 읽은 뒤 저장하기 전에 다른 작업이 다른 항목을 완료해도
두 완료 기록이 모두 남는지 (목록 전체 덮어쓰기 → 바뀐 항목만 저장)."""
import copy
import datetime as dt
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

from channels.discord import message_text  # noqa: E402
from fakes import TenancyFake  # noqa: E402

D = dt.date(2026, 12, 21)
SP = "\u2005"


class RaceRepo(TenancyFake):
    """실제 저장소처럼 읽을 때마다 복사본을 준다. 첫 읽기 직후 race()가 다른 요청의 저장을 흉내 낸다"""

    def __init__(self, items, race_index, profile=None):
        self.stored = {"messageId": "m1", "items": copy.deepcopy(items), "notes": []}
        self.race_index, self.reads = race_index, 0
        self.profile = profile or {"userId": "u1", "discordId": "42", "baseLevel": 13}

    def get_mission(self, uid, day):
        mission = copy.deepcopy(self.stored)
        self.reads += 1
        if self.reads == 1:  # 이 작업이 읽은 직후, 다른 요청이 다른 항목을 완료해 저장
            self.stored["items"][self.race_index].update(status="done", doneAt="other")
        return mission

    def update_mission_items(self, uid, day, items):
        self.stored["items"] = copy.deepcopy(items)

    def set_mission_notes(self, uid, day, notes):
        self.stored["notes"] = notes

    def get_profile(self, uid):
        return self.profile

    def find_github_link(self, repo):
        return {"userId": "u1", "secret": "s3cret"}

    def statuses(self):
        return [it["status"] for it in self.stored["items"]]


HABIT = {"type": "habit", "kind": "wake", "id": "habit-wake", "title": "기상", "status": "todo"}
BOJ = {"type": "algorithm", "source": "boj", "id": 1182, "title": "부분수열의 합", "level": 9, "status": "todo"}


def test_verify_sync_solved_keeps_concurrent_completion():
    from core import verify

    class Solved:
        def has_solved(self, handle, pid):
            return True

    repo = RaceRepo([dict(BOJ, verifier="solvedac"), HABIT], race_index=1)
    assert verify.sync_solved(repo, Solved(), {"userId": "u1", "solvedHandle": "h"}, D, "t") == 1
    assert repo.statuses() == ["done", "done"]


def test_applications_sync_today_keeps_concurrent_completion():
    from core import applications as ap
    from test_applications import Notion, page
    pages = [page("p1", "토스", deadline="2026-12-21", submitted=True)]
    items = ap.deadline_items([ap.parse_page(page("p1", "토스", deadline="2026-12-21"))], D) + [HABIT]
    repo = RaceRepo(items, race_index=1)
    out = ap.sync_today(repo, Notion(pages), {"userId": "u1", "notionApplyDbId": "db"}, D, "t")
    assert out["newly"] == 1 and repo.statuses() == ["done", "done"]
    assert [it["status"] for it in out["mission"]["items"]] == ["done", "done"]  # 돌려주는 미션도 최신


def test_scrap_sync_keeps_concurrent_completion():
    from core import scrap
    from test_scrap import LONG, SNotion, para, spage
    notion = SNotion([spage("p", "기사", "2026-12-21T03:00:00.000Z", url="https://x")], {"p": [para(LONG)]})
    items = [{"type": "habit", "kind": "scrap", "id": "habit-scrap", "title": "스크랩", "status": "todo"}, HABIT]
    repo = RaceRepo(items, race_index=1)
    assert scrap.sync_scrap(repo, notion, {"userId": "u1", "notionScrapDbId": "db"}, D, "t")["newly"] == 1
    assert repo.statuses() == ["done", "done"] and repo.stored["items"][0]["proof"]["source"] == "notion"


def test_mark_proof_done_keeps_concurrent_completion():
    import test_discord_handler as td
    repo = RaceRepo([HABIT, BOJ], race_index=1)
    assert td.handler_module.mark_proof_done(repo, "u1", D, "wake", "t")
    assert repo.statuses() == ["done", "done"]


def test_github_push_keeps_concurrent_completion_and_renders_latest(monkeypatch):
    import test_github as tg
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "https://hook")
    repo = RaceRepo([BOJ, HABIT], race_index=1)
    edits = []
    headers, body = tg._push([f"백준/Silver/1182.{SP}부분수열의{SP}합/x.py"])
    status, res = tg.handler_module.github_push(headers, body, repo, send_edit=lambda *a: edits.append(a),
                                                send_post=lambda *a: None)
    assert status == 200 and res["updated"] == 1
    assert repo.statuses() == ["done", "done"]
    assert "**2/2**" in message_text(edits[0][2])  # 메시지도 다른 요청이 완료한 습관까지 반영


def test_save_item_changes_writes_only_changed_fields():
    from core.mission import save_item_changes
    calls = []

    class R:
        def set_mission_item(self, uid, day, index, item_id, fields):
            calls.append((index, item_id, fields))
            return True

    before = [dict(BOJ), dict(HABIT), {"type": "apply", "kind": "daily", "id": "a", "progress": 0, "status": "todo"}]
    after = copy.deepcopy(before)
    after[0].update(status="done", doneAt="t")
    after[2]["progress"] = 1
    assert save_item_changes(R(), "u1", D, before, after) == 2
    assert calls == [(0, 1182, {"status": "done", "doneAt": "t"}), (2, "a", {"progress": 1})]
