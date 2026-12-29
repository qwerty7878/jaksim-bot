"""스터디 분리 · 역할 · 한도 · 탈퇴 (실제 저장소 코드를 가짜 DynamoDB로 확인)"""
import datetime as dt
import os
import sys

import boto3
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

moto = pytest.importorskip("moto")

from core.commands import handle_command  # noqa: E402
from core.tenancy import can, study_groups, webhook_for  # noqa: E402

D = dt.date(2026, 12, 21)
HOOK_A = "https://discord.com/api/webhooks/1/a"


@pytest.fixture
def repo(monkeypatch):
    monkeypatch.setenv("AWS_DEFAULT_REGION", "ap-northeast-2")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "test")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "test")
    with moto.mock_aws():
        boto3.client("dynamodb").create_table(
            TableName="t", BillingMode="PAY_PER_REQUEST",
            KeySchema=[{"AttributeName": "PK", "KeyType": "HASH"}, {"AttributeName": "SK", "KeyType": "RANGE"}],
            AttributeDefinitions=[{"AttributeName": "PK", "AttributeType": "S"},
                                  {"AttributeName": "SK", "AttributeType": "S"}])
        from core.repo import Repo
        yield Repo("t")


class Solved:
    def lookup_user(self, h):
        return {"handle": h, "level": 13}


def register(repo, discord_id, guild="G1"):
    return handle_command("등록", discord_id, {"백준아이디": f"boj{discord_id}"}, repo, Solved(), guild_id=guild)


def test_first_member_is_owner_and_defaults_are_set(repo):
    assert "스터디장" in register(repo, "1")
    assert "스터디원" in register(repo, "2")
    assert "가입했어요" not in register(repo, "2")  # 다시 등록해도 중복 가입하지 않는다
    uid = repo.find_user_id_by_discord("1")
    p = repo.get_profile(uid)
    assert p["timezone"] == "Asia/Seoul" and p["plan"] == "free" and p["primaryStudyId"]
    assert len(repo.list_members(p["primaryStudyId"])) == 2


def test_dm_registration_is_personal_mode(repo):
    handle_command("등록", "9", {"백준아이디": "x"}, repo, Solved(), guild_id=None)
    assert repo.list_studies() == []
    assert "서버 안에서" in handle_command("스터디", "9", {}, repo, guild_id=None)


def test_only_owner_or_admin_can_set_channel(repo):
    register(repo, "1"), register(repo, "2")
    assert "스터디장이나 운영진만" in handle_command("스터디", "2", {"채널웹훅": HOOK_A}, repo, guild_id="G1")
    assert "웹훅 주소를 넣어" in handle_command("스터디", "1", {"채널웹훅": "http://evil"}, repo, guild_id="G1")
    assert "✅" in handle_command("스터디", "1", {"채널웹훅": HOOK_A}, repo, guild_id="G1")
    info = handle_command("스터디", "2", {}, repo, guild_id="G1")
    assert "2명" in info and "전용 채널" in info and HOOK_A not in info
    assert can("admin", "study.configure") and not can("member", "study.configure")


def test_groups_keep_studies_apart(repo):
    register(repo, "1", "G1"), register(repo, "2", "G2"), register(repo, "3", "G2")
    handle_command("스터디", "1", {"채널웹훅": HOOK_A}, repo, guild_id="G1")
    # 1번은 G2에도 가입하지만 미션은 처음 가입한 G1에만 간다
    register(repo, "1", "G2")
    groups = study_groups(repo, "https://default")
    by_hook = {g["webhook"]: sorted(p["discordId"] for p in g["profiles"]) for g in groups}
    assert by_hook == {HOOK_A: ["1"], "https://default": ["2", "3"]}
    p1 = repo.get_profile(repo.find_user_id_by_discord("1"))
    assert webhook_for(repo, p1, "https://default") == HOOK_A


def test_ai_quota_stops_at_limit(repo):
    assert [repo.consume_ai_quota("u", D, 2) for _ in range(3)] == [True, True, False]
    assert repo.consume_ai_quota("u", D + dt.timedelta(days=1), 2)  # 날짜가 바뀌면 다시


def test_claim_once(repo):
    assert repo.claim_once("review#a#1") and not repo.claim_once("review#a#1")


def test_leave_deletes_everything_and_passes_ownership(repo):
    register(repo, "1"), register(repo, "2")
    uid = repo.find_user_id_by_discord("1")
    sid = repo.get_profile(uid)["primaryStudyId"]
    repo.save_github_link(uid, "me/algo")
    repo.save_mission(uid, D, [])
    assert "확인" in handle_command("탈퇴", "1", {}, repo)  # 확인 문구 없으면 지우지 않는다
    assert repo.find_user_id_by_discord("1")
    assert "탈퇴를 마쳤어요" in handle_command("탈퇴", "1", {"확인": "탈퇴"}, repo)
    assert repo.find_user_id_by_discord("1") is None and repo.get_profile(uid) is None
    assert repo.get_mission(uid, D) is None and repo.find_github_link("me/algo") is None
    members = repo.list_members(sid)
    assert [m["role"] for m in members] == ["owner"]  # 남은 사람이 스터디장이 된다


def test_mail_link_rotation_quota_attr_and_release(repo):
    register(repo, "1")
    uid = repo.find_user_id_by_discord("1")
    k1, s1 = repo.save_mail_link(uid)
    k2, _ = repo.save_mail_link(uid)  # 다시 만들면 예전 키는 못 쓴다
    assert repo.find_mail_link(k1) is None and repo.find_mail_link(k2)["userId"] == uid
    # 메일 분류 한도는 AI 리뷰 한도와 따로 센다
    assert repo.consume_ai_quota(uid, D, 1) and not repo.consume_ai_quota(uid, D, 1)
    assert repo.consume_ai_quota(uid, D, 1, attr="mailCalls")
    assert repo.claim_once("mail#x") and not repo.claim_once("mail#x")
    repo.release("mail#x")
    assert repo.claim_once("mail#x")
    handle_command("탈퇴", "1", {"확인": "탈퇴"}, repo)
    assert repo.find_mail_link(k2) is None


def test_set_goal_persists(repo):
    register(repo, "1")
    uid = repo.find_user_id_by_discord("1")
    repo.set_goal(uid, "frontend")
    assert repo.get_profile(uid)["goal"] == "frontend"


def test_hub_repo_flow(repo):
    uid = repo.ensure_user("d1")
    assert repo.ensure_user("d1") == uid and repo.get_profile(uid)["plan"] == "free"
    repo.set_job(uid, "marketing")
    repo.set_home_guild(uid, "G1")
    repo.set_home_guild(uid, "G2")  # 처음 서버 유지
    p = repo.get_profile(uid)
    assert p["job"] == "marketing" and p["homeGuildId"] == "G1"
    assert repo.add_points(uid, 5) == 5 and repo.add_points(uid, 10) == 15

    repo.save_guild_config("G1", {"startChannelId": "C", "recruitTags": {"family:dev": "t1"}})
    assert repo.get_guild_config("G1")["recruitTags"]["family:dev"] == "t1" and repo.get_guild_config(None) is None

    s = repo.create_hub_study("G1", uid, {"name": "s", "job": "marketing", "family": "biz", "kind": "resume",
                                          "capacity": 2})
    assert [x["studyId"] for x in repo.list_recruiting("G1", "biz")] == [s["studyId"]]
    assert repo.get_profile(uid).get("primaryStudyId") is None  # 채널이 생기기 전에는 기본 스터디가 아니다
    u2, u3 = repo.ensure_user("d2"), repo.ensure_user("d3")
    assert repo.join_hub_study(s["studyId"], u2) == "joined"
    assert repo.join_hub_study(s["studyId"], u2) == "already"
    assert repo.join_hub_study(s["studyId"], u3) == "full"
    repo.update_study(s["studyId"], status="active", channelId="CH", webhookUrl="https://w")
    repo.close_recruit("G1", "biz", s["studyId"])
    assert repo.list_recruiting("G1", "biz") == [] and repo.get_study(s["studyId"])["webhookUrl"] == "https://w"
    repo.set_primary_study(uid, s["studyId"])
    assert repo.get_profile(uid)["primaryStudyId"] == s["studyId"]

    assert repo.record_verify(uid, D, "wake") and not repo.record_verify(uid, D, "wake")
    repo.save_job_question("marketing", D, {"title": "Q1", "key": ["a"]})
    repo.save_job_question("marketing", D + dt.timedelta(days=1), {"title": "Q2", "key": ["b"]})
    assert repo.get_job_question("marketing", D)["title"] == "Q1"
    assert repo.recent_job_questions("marketing") == ["Q1", "Q2"]



def test_refund_ai_quota(repo):
    assert repo.consume_ai_quota("u", D, 1, attr="mailCalls")
    assert not repo.consume_ai_quota("u", D, 1, attr="mailCalls")
    repo.refund_ai_quota("u", D, attr="mailCalls")
    assert repo.consume_ai_quota("u", D, 1, attr="mailCalls")
    repo.refund_ai_quota("x", D)  # 기록이 없어도 오류 없이 넘어간다



def test_settings_solo_certs_persist(repo):
    uid = repo.ensure_user("d1")
    repo.set_settings(uid, {"counts": {"algo": 5}, "habits": ["wake"], "wakeTime": "07:00"})
    repo.set_solo(uid, True)
    repo.set_certs(uid, [{"name": "ADsP", "examDate": "2027-03-01"}])
    p = repo.get_profile(uid)
    assert p["settings"]["counts"]["algo"] == 5 and p["solo"] is True and p["certs"][0]["name"] == "ADsP"


def test_set_mission_item_touches_only_that_item(repo):
    repo.save_mission("u", D, [{"type": "interview", "id": 3, "status": "todo"},
                               {"type": "habit", "id": "habit-wake", "status": "todo"}])
    other = repo.get_mission("u", D)["items"]
    other[1]["status"] = "done"
    repo.update_mission_items("u", D, other)  # 그 사이 다른 요청이 습관을 완료
    assert repo.set_mission_item("u", D, 0, 3, {"status": "done", "score": 88, "doneAt": "t"})
    items = repo.get_mission("u", D)["items"]
    assert items[0] == {"type": "interview", "id": 3, "status": "done", "score": 88, "doneAt": "t"}
    assert items[1]["status"] == "done"
    assert not repo.set_mission_item("u", D, 1, 3, {"status": "done"})  # 자리에 다른 항목이면 쓰지 않음


def test_set_mission_item_with_nested_value(repo):
    repo.save_mission("u", D, [{"type": "habit", "kind": "scrap", "id": "habit-scrap", "status": "todo"},
                               {"type": "apply", "kind": "daily", "id": "a", "progress": 0, "status": "todo"}])
    assert repo.set_mission_item("u", D, 0, "habit-scrap",
                                 {"status": "done", "proof": {"source": "notion", "title": "기사"}})
    assert repo.set_mission_item("u", D, 1, "a", {"progress": 2})
    items = repo.get_mission("u", D)["items"]
    assert items[0]["proof"] == {"source": "notion", "title": "기사"} and items[1]["progress"] == 2


def test_apply_days_are_saved_per_user_and_deleted_on_leave(repo):
    register(repo, "1")
    uid = repo.find_user_id_by_discord("1")
    repo.save_apply_day(uid, "p1", dt.date(2026, 12, 8))
    repo.save_apply_day(uid, "p2", None)  # 불합격 메일로 만든 행: 지원한 날을 모름
    repo.save_apply_day("other", "p3", D)
    assert repo.get_apply_days(uid) == {"p1": dt.date(2026, 12, 8), "p2": None}
    repo.delete_user(uid, "1")
    assert repo.get_apply_days(uid) == {}


def test_reroll_changes_only_unsolved_algorithm_problems(repo, monkeypatch):
    """오늘 미션 다시 뽑기: 안 푼 백준만 바뀌고 완료 기록·다른 항목·메시지 ID는 그대로 (실제 저장소 코드)"""
    import importlib.util
    spec = importlib.util.spec_from_file_location("sched_reroll", os.path.join(ROOT, "functions", "scheduler_jobs", "handler.py"))
    sched = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sched)
    monkeypatch.setattr(sched, "today_kst", lambda: D)
    register(repo, "1")
    uid = repo.find_user_id_by_discord("1")
    algo = lambda pid, label, st: {"type": "algorithm", "source": "boj", "id": pid, "title": f"옛 {pid}", "level": 14,  # noqa: E731
                                   "label": label, "verifier": "solvedac", "status": st}
    items = [algo(1, "쉬움", "done"), algo(2, "적당", "todo"), algo(3, "도전", "todo"),
             {"type": "sql", "source": "programmers", "id": 9, "title": "SQL", "level": 1, "status": "done"},
             {"type": "interview", "track": "cs_basic", "id": 71, "title": "GC", "status": "todo"}]
    repo.save_mission(uid, D, items, ["메모"])
    repo.set_mission_message(uid, D, "MSG")

    class Client:
        n = 100

        def random_problem(self, q):
            Client.n += 1
            return {"id": Client.n, "title": f"새 {Client.n}", "level": 10}
    from channels.discord import message_text
    edits = []
    out = sched.reroll(repo, Client(), HOOK_A, edit=lambda url, mid, msg: edits.append((mid, msg)))
    m = repo.get_mission(uid, D)
    assert out["changed"] == 2 and out["redrawn"] == 1 and out["failed"] == []
    assert [it["id"] for it in m["items"]] == [1, 102, 103, 9, 71] and m["items"][1]["title"] == "새 102"
    assert [it["status"] for it in m["items"]] == ["done", "todo", "todo", "done", "todo"]
    assert m["messageId"] == "MSG" and m["notes"] == ["메모"] and m["items"][3] == {**items[3]}
    assert len(edits) == 1 and edits[0][0] == "MSG" and "새 103" in message_text(edits[0][1])
    assert edits[0][1]["components"][-1]["components"][0]["custom_id"] == "st:1:20261221"  # 공부하러 가기 버튼

    class Empty:
        def random_problem(self, q):
            return None
    assert sched.reroll(repo, Empty(), HOOK_A, edit=lambda *a: None)["changed"] == 0  # 못 찾으면 원래 문제 유지
    assert [it["id"] for it in repo.get_mission(uid, D)["items"]] == [1, 102, 103, 9, 71]
