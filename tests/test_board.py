"""주간 현황표: 요일별 결과·합계, 매일 같은 메시지를 고치는지"""
import datetime as dt
import importlib.util
import os

from channels import hub
from channels.discord_bot import DiscordError
from core.board import board_view

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MON = dt.date(2026, 12, 21)


def item(type_, done, **kw):
    return {"type": type_, "id": 1, "title": "t", "status": "done" if done else "todo", **kw}


class Repo:
    def __init__(self):
        self.boards = {}
        self.missions = {
            ("u1", 0): [item("algorithm", True), item("habit", True, kind="apply")],
            ("u1", 1): [item("algorithm", True), item("sql", False)],
            ("u1", 3): [item("interview", False)],
            ("u2", 0): [item("sql", True)], ("u2", 1): [item("sql", True)]}

    def get_mission(self, uid, day):
        items = self.missions.get((uid, (day - MON).days))
        return {"items": items} if items else None

    def list_profiles(self):
        return [{"userId": u, "discordId": u[1:], "homeGuildId": g} for u, g in (("u1", "G"), ("u2", "G"), ("u3", "G"), ("u4", "X"))]

    def list_guild_configs(self):
        return [{"guildId": "G", "rankingChannelId": "R"}, {"guildId": "X"}]

    def get_board_message(self, gid, week):
        return self.boards.get((gid, week))

    def save_board_message(self, gid, week, mid):
        self.boards[(gid, week)] = mid


class Bot:
    def __init__(self):
        self.sent, self.edited, self.error = [], [], None

    def send(self, channel, msg):
        self.sent.append((channel, msg))
        return {"id": f"m{len(self.sent)}"}

    def edit_message(self, channel, mid, msg):
        if self.error:
            raise DiscordError(self.error)
        self.edited.append((mid, msg))


def sched():
    spec = importlib.util.spec_from_file_location("sched_board", os.path.join(ROOT, "functions", "scheduler_jobs", "handler.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_table_marks_and_totals():
    text = hub.board_message(board_view(Repo(), Repo().list_profiles(), MON + dt.timedelta(days=3)))["content"]
    lines = text.split("\n")
    assert lines[2].startswith("✅✅➖➖⬜⬜⬜ <@2> · **2일** 성공 · 완료 2/2 (100%)")  # 성공한 날이 많은 순
    assert lines[4].startswith("✅🔺➖❌⬜⬜⬜ <@1> · **1일** 성공 · 완료 3/5 (60%)")
    assert lines[5] == "-# 백준 2 · SQL 0 · 면접 0 · 지원 1 · 습관 0"
    assert "<@3>" not in text and "12/21 ~ 12/27" in text and "12/24까지 반영" in text
    assert "최종 결과" in hub.board_message(board_view(Repo(), Repo().list_profiles(), MON + dt.timedelta(days=6)))["content"]


def test_one_message_per_week_edited_daily():
    s, repo, bot = sched(), Repo(), Bot()
    assert s.update_boards(repo, MON, bot) == 1 and len(bot.sent) == 1 and bot.sent[0][0] == "R"
    assert bot.sent[0][1]["allowed_mentions"] == hub.NO_MENTIONS
    assert s.update_boards(repo, MON + dt.timedelta(days=1), bot) == 1
    assert len(bot.sent) == 1 and bot.edited[0][0] == "m1"  # 새 공지 없이 고치기만
    bot.error = 500
    assert s.update_boards(repo, MON + dt.timedelta(days=2), bot) == 0 and len(bot.sent) == 1  # 일시 오류로 표가 두 개 되지 않게
    bot.error = 404
    assert s.update_boards(repo, MON + dt.timedelta(days=2), bot) == 1 and len(bot.sent) == 2  # 지워졌으면 다시 올림
    assert s.update_boards(repo, MON, None) == 0  # 봇을 못 써도 예외가 새지 않는다
    bot.error = None
    repo.missions[("u1", 7)] = [item("sql", True)]
    assert s.update_boards(repo, MON + dt.timedelta(days=7), bot) == 1 and len(bot.sent) == 3  # 새 주는 새 표


def test_long_table_fits_discord_limit():
    row = {"marks": ["done"] * 7, "days": 7, "done": 100, "total": 100, "kinds": [("백준", 21), ("SQL", 7)]}
    for n in (5, 20, 80):
        rows = [{**row, "discordId": str(10 ** 18 + i)} for i in range(n)]
        text = hub.board_message({"start": MON, "end": MON, "judged": MON, "rows": rows})["content"]
        assert len(text) <= 2000 and ("…외" in text) == (text.count("<@") < n)


def test_real_repo_keeps_board_out_of_guild_configs(monkeypatch):
    import boto3
    import moto
    for k, v in (("AWS_DEFAULT_REGION", "ap-northeast-2"), ("AWS_ACCESS_KEY_ID", "test"), ("AWS_SECRET_ACCESS_KEY", "test")):
        monkeypatch.setenv(k, v)
    with moto.mock_aws():
        boto3.client("dynamodb").create_table(
            TableName="t", BillingMode="PAY_PER_REQUEST",
            KeySchema=[{"AttributeName": "PK", "KeyType": "HASH"}, {"AttributeName": "SK", "KeyType": "RANGE"}],
            AttributeDefinitions=[{"AttributeName": n, "AttributeType": "S"} for n in ("PK", "SK")])
        from core.repo import Repo as Real
        r = Real("t")
        r.save_guild_config("G", {"rankingChannelId": "R"})
        r.save_board_message("G", MON, "m1")
        assert r.get_board_message("G", MON) == "m1" and r.get_board_message("G", MON + dt.timedelta(days=7)) is None
        assert len(r.list_guild_configs()) == 1 and r.get_guild_config("G")["rankingChannelId"] == "R"
