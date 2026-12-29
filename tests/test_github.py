"""백준허브 커밋 -> 미션 자동 체크 테스트"""

import datetime as dt
import hashlib
import hmac
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core.commands import handle_command
from core.github import mark_done, normalize_repo, solved_from_paths, verify_signature
from core.mission import today_kst

SP = "\u2005"  # 백준허브가 폴더 이름에 쓰는 특수 공백


def test_normalize_repo():
    assert normalize_repo("https://github.com/qwerty7878/Algorithm") == "qwerty7878/algorithm"
    assert normalize_repo("qwerty7878/Algorithm.git") == "qwerty7878/algorithm"
    assert normalize_repo("github.com/a/b/") == "a/b"
    assert normalize_repo("그냥문자") is None


def test_solved_from_real_baekjoonhub_paths():
    paths = [
        f"백준/Silver/1182.{SP}부분수열의{SP}합/README.md",
        f"백준/Silver/1182.{SP}부분수열의{SP}합/부분수열의{SP}합.py",
        f"프로그래머스/lv2/59034.{SP}모든{SP}레코드{SP}조회하기/README.md",
        f"정올/Bronze/1000.{SP}두{SP}정수{SP}더하기/README.md",  # 미션 대상 아님
        "README.md",
    ]
    assert solved_from_paths(paths) == {("boj", 1182), ("programmers", 59034)}


def test_verify_signature():
    body = b'{"a":1}'
    sig = "sha256=" + hmac.new(b"s3cret", body, hashlib.sha256).hexdigest()
    assert verify_signature("s3cret", body, sig)
    assert not verify_signature("other", body, sig)
    assert not verify_signature("s3cret", body, None)


def test_mark_done_only_counts_new():
    items = [{"source": "boj", "id": 1182, "status": "todo"}, {"source": "boj", "id": 7, "status": "done"}]
    assert mark_done(items, {("boj", 1182), ("boj", 7)}, "t") == 1
    assert items[0]["status"] == "done" and items[0]["doneAt"] == "t"


# ── /깃허브 명령 ──
class LinkRepo:
    def __init__(self, user_id="u1", links=None):
        self.user_id, self.links = user_id, links or {}

    def find_user_id_by_discord(self, _):
        return self.user_id

    def find_github_link(self, repo):
        return self.links.get(repo)

    def save_github_link(self, user_id, repo):
        self.links[repo] = {"userId": user_id, "secret": "SECRET"}
        return "SECRET"


def test_github_command_gives_setup_steps():
    repo = LinkRepo()
    msg = handle_command("깃허브", "42", {"저장소": "https://github.com/qwerty7878/Algorithm"},
                         repo=repo, base_url="https://abc.lambda-url.aws/")
    assert "qwerty7878/algorithm" in repo.links
    assert "`https://abc.lambda-url.aws/github`" in msg and "`SECRET`" in msg
    assert "github.com/qwerty7878/algorithm/settings/hooks/new" in msg


def test_github_command_requires_register_and_blocks_others_repo():
    assert "/등록" in handle_command("깃허브", "42", {"저장소": "a/b"}, repo=LinkRepo(user_id=None))
    repo = LinkRepo(links={"a/b": {"userId": "someone", "secret": "x"}})
    assert "다른 사람" in handle_command("깃허브", "42", {"저장소": "a/b"}, repo=repo)


# ── 웹훅 처리 ──
os.environ.setdefault("DISCORD_PUBLIC_KEY", "00" * 32)
sys.path.insert(0, os.path.join(ROOT, "functions", "discord_handler"))

from channels.discord import message_text  # noqa: E402
import importlib  # noqa: E402
handler_module = importlib.import_module("handler")


from fakes import TenancyFake  # noqa: E402


class PushRepo(TenancyFake):
    def __init__(self, mission):
        self.mission, self.updated = mission, None

    def find_github_link(self, repo):
        return {"userId": "u1", "secret": "s3cret"} if repo == "qwerty7878/algorithm" else None

    def get_mission(self, user_id, day):
        return self.mission

    def update_mission_items(self, user_id, day, items):
        self.updated = items

    def get_profile(self, user_id):
        return {"discordId": "42", "baseLevel": 13}


def _push(paths, event="push"):
    body = json.dumps({"repository": {"full_name": "qwerty7878/Algorithm"},
                       "commits": [{"added": paths, "modified": []}]})
    sig = "sha256=" + hmac.new(b"s3cret", body.encode(), hashlib.sha256).hexdigest()
    return {"x-github-event": event, "x-hub-signature-256": sig}, body


def _mission():
    return {"messageId": "m1", "items": [
        {"type": "algorithm", "source": "boj", "id": 1182, "title": "부분수열의 합", "level": 9, "status": "todo"},
        {"type": "algorithm", "source": "boj", "id": 2012, "title": "등수 매기기", "level": 8, "status": "todo"},
    ]}


def test_push_marks_done_and_edits_message(monkeypatch):
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "https://hook")
    edits, posts = [], []
    repo = PushRepo(_mission())
    headers, body = _push([f"백준/Silver/1182.{SP}부분수열의{SP}합/README.md"])
    status, res = handler_module.github_push(headers, body, repo,
                                             send_edit=lambda *a: edits.append(a), send_post=lambda *a: posts.append(a))
    assert status == 200 and res["updated"] == 1
    assert repo.updated[0]["status"] == "done"
    url, msg_id, payload = edits[0]
    assert msg_id == "m1" and "**1/2**" in message_text(payload) and "✅ ~~부분수열의 합" in message_text(payload)
    assert posts == []  # 아직 다 안 풀었으니 축하 메시지 없음


def test_push_all_done_posts_celebration(monkeypatch):
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "https://hook")
    posts = []
    headers, body = _push([f"백준/Silver/1182.{SP}a/x.py", f"백준/Silver/2012.{SP}b/x.py"])
    handler_module.github_push(headers, body, PushRepo(_mission()),
                               send_edit=lambda *a: None, send_post=lambda *a: posts.append(a))
    assert "🎉 <@42>" in posts[0][1]["content"]


def test_push_rejects_bad_signature_and_unknown_repo():
    headers, body = _push([])
    headers["x-hub-signature-256"] = "sha256=00"
    assert handler_module.github_push(headers, body, PushRepo(_mission()))[0] == 401
    body2 = body.replace("qwerty7878/Algorithm", "x/y")
    assert handler_module.github_push(headers, body2, PushRepo(_mission()))[0] == 404


def test_ping_event_ok():
    headers, body = _push([], event="ping")
    assert handler_module.github_push(headers, body, PushRepo(None))[1]["message"] == "connected"


# ── 아침 미션: 하루 한 번 ──
def test_morning_skips_users_who_already_have_mission(monkeypatch):
    sys.path.insert(0, os.path.join(ROOT, "functions", "scheduler_jobs"))
    spec = importlib.util.spec_from_file_location("sched", os.path.join(ROOT, "functions", "scheduler_jobs", "handler.py"))
    sched = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sched)

    from fakes import TenancyFake

    class R(TenancyFake):
        def __init__(self):
            self.saved, self.msg = [], []

        def list_profiles(self):
            return [{"userId": "u1", "discordId": "1", "bojHandle": "a", "baseLevel": 13},
                    {"userId": "u2", "discordId": "2", "bojHandle": "b", "baseLevel": 8}]

        def get_mission(self, uid, day):
            return {"items": []} if uid == "u1" else None

        def save_mission(self, uid, day, items, notes=None):
            self.saved.append(uid)

        def set_mission_message(self, uid, day, mid):
            self.msg.append((uid, mid))

    class C:
        def random_problem(self, q):
            return {"id": 1, "title": "t", "level": 8}

    r = R()
    res = sched.morning(r, C(), "https://hook", send=lambda url, payload: "MSG")
    assert res["sent"] == 1 and res["skipped"] == 1 and r.saved == ["u2"] and r.msg == [("u2", "MSG")]
    r2 = R()
    assert sched.morning(r2, C(), "https://hook", force=True, send=lambda u, p: "M")["sent"] == 2


def test_push_handles_dynamodb_decimals_and_redeliver(monkeypatch):
    from decimal import Decimal
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "https://hook")
    mission = {"messageId": "m1", "items": [
        {"type": "algorithm", "source": "boj", "id": Decimal(20310), "title": "타노스", "level": Decimal(8), "status": "todo"},
    ]}
    edits = []
    headers, body = _push([f"백준/Silver/20310. 타노스/타노스.py"])
    repo = PushRepo(mission)
    st, res = handler_module.github_push(headers, body, repo, send_edit=lambda *a: edits.append(a), send_post=lambda *a: None)
    assert st == 200 and res["updated"] == 1 and "실버3" in message_text(edits[0][2])
    # 같은 커밋을 다시 보내도(Redeliver) 메시지는 다시 그린다
    st, res = handler_module.github_push(headers, body, repo, send_edit=lambda *a: edits.append(a), send_post=lambda *a: None)
    assert st == 200 and res["updated"] == 0 and len(edits) == 2


def test_push_with_habit_and_string_id_items_does_not_crash(monkeypatch):
    """습관('habit-wake')·자격증 같은 문자열 id 항목이 섞여 있어도 커밋 자동 체크가 된다"""
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "https://hook")
    mission = _mission()
    mission["items"] += [
        {"type": "habit", "kind": "wake", "id": "habit-wake", "title": "기상", "status": "todo"},
        {"type": "cert", "id": "cert-정보처리기사", "title": "정보처리기사 공부", "status": "done"},
        {"type": "interview", "track": "job", "id": 20261221, "title": "직무 질문", "status": "todo"},
    ]
    repo = PushRepo(mission)
    headers, body = _push([f"백준/Silver/1182.{SP}부분수열의{SP}합/x.py"])
    status, res = handler_module.github_push(headers, body, repo, send_edit=lambda *a: None,
                                             send_post=lambda *a: None, enqueue=lambda j: None)
    assert status == 200 and res["updated"] == 1
    assert repo.updated[0]["status"] == "done" and repo.updated[2]["status"] == "todo"


def test_problem_key_only_for_problems():
    from core.github import problem_key
    assert problem_key({"source": "boj", "id": "1182"}) == ("boj", 1182)
    assert problem_key({"type": "habit", "id": "habit-wake"}) is None
    assert problem_key({"source": "boj", "id": "abc"}) is None
