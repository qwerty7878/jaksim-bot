"""정해진 시간에 실행되는 작업 (EventBridge Scheduler가 호출).

event = {"job": "morning"}  -> 모든 사용자의 오늘 미션 생성 + 디스코드 채널에 전송
         이미 오늘 미션이 있는 사람은 건너뛴다 (하루 한 번).
event = {"job": "morning", "force": true}  -> 테스트용: 오늘 미션을 새로 뽑아 다시 보낸다
event = {"job": "reroll"}  -> 수동: 오늘 미션의 안 푼 백준 문제만 새로 뽑고 같은 메시지를 다시 그린다 (완료 기록은 그대로)
event = {"job": "evening"}  -> 밤 10시: 오늘 미션이 남은 사람에게만 리마인드
event = {"job": "judge"}    -> 자정 직후: 어제 미션 성공/실패 판정, 연속 기록 갱신, 결과 요약 1개 전송
event = {"job": "judge", "date": "2026-12-19"}  -> 테스트용: 그 날짜를 판정
수동 실행: aws lambda invoke --function-name daily-study-bot-scheduler-jobs \
           --cli-binary-format raw-in-base64-out --payload '{"job":"morning"}' out.json
"""

import datetime as dt
import json
import os

from channels import discord
from core.daily import judge as judge_items, next_streak, remind_view, summary_view
from core.jobs import job_of
from core.mission import KST, build_mission, mission_view, today_kst
from core.recommend import load_sql_problems, pick_algorithm
from core.solvedac import SolvedAcError
from core.tenancy import study_groups
from core.tiers import DEFAULT_LEVEL


def get_notion():
    if not os.environ.get("NOTION_TOKEN"):
        return None
    from core.notion import NotionClient
    return NotionClient()


def apply_extras(notion, profile: dict, day: dt.date, cache: dict) -> tuple[list[dict], list[str]]:
    """지원 현황 DB에서 오늘 미션에 넣을 항목과 브리핑. 노션이 실패해도 미션은 나간다"""
    db = profile.get("notionApplyDbId")
    if not db or notion is None:
        return [], []
    from core import applications
    from core.notion import NotionError
    try:
        if db not in cache:
            cache[db] = applications.load_applications(notion, db)
        apps = cache[db]
    except NotionError as e:
        print(json.dumps({"level": "error", "user": profile["userId"], "notion_apply": e.code}))
        return [], []
    items = applications.deadline_items(apps, day) + applications.daily_goal_item(int(profile.get("applyDailyGoal") or 0))
    return items, applications.briefing(apps, day)


def sync_applies(repo, notion, profile: dict, day: dt.date) -> None:
    """밤 리마인드·판정 전에 노션 제출 여부를 다시 반영"""
    if not profile.get("notionApplyDbId") or notion is None:
        return
    from core.applications import sync_today
    from core.notion import NotionError
    try:
        sync_today(repo, notion, profile, day, dt.datetime.now(KST).isoformat())
    except NotionError as e:
        print(json.dumps({"level": "error", "user": profile["userId"], "notion_sync": e.code}))


def sync_scrap_for(repo, notion, profile: dict, day: dt.date) -> None:
    """노션 기사 스크랩 DB에 오늘 쓴 글이 있으면 스크랩 습관 완료"""
    if not profile.get("notionScrapDbId") or notion is None:
        return
    from core.notion import NotionError
    from core.scrap import sync_scrap
    try:
        sync_scrap(repo, notion, profile, day, dt.datetime.now(KST).isoformat())
    except NotionError as e:
        print(json.dumps({"level": "error", "user": profile["userId"], "notion_scrap": e.code}))


def sync_solved_for(repo, client, profile: dict, day: dt.date) -> None:
    """깃허브 없이 solved.ac로 확인하는 사람: 리마인드·판정 전에 다시 확인"""
    if profile.get("githubRepo") or client is None:
        return
    from core.verify import sync_solved
    sync_solved(repo, client, profile, day, dt.datetime.now(KST).isoformat())


def get_solvedac():
    from core.solvedac import SolvedAcClient
    try:
        return SolvedAcClient()
    except KeyError:  # 키 설정이 없으면 확인을 건너뛴다
        return None


def load_notion_cs() -> list[dict] | None:
    """노션 '매일메일' CS 질문 목록. 노션 설정이 없거나 실패하면 None (CS 심화만 빠진다)"""
    db = os.environ.get("NOTION_CS_DB_ID")
    if not (db and os.environ.get("NOTION_TOKEN")):
        return None
    from core import interview
    from core.notion import NotionClient, NotionError
    try:
        return interview.load_notion_questions(NotionClient(), db)
    except NotionError as e:
        print(json.dumps({"level": "error", "notion": e.code}))
        return None


def todays_interview_questions(day: dt.date, notion_qs: list[dict] | None = None, cs_exclude=(),
                               job_question: dict | None = None, counts: dict | None = None) -> list[dict]:
    """오늘의 면접 질문 (인성 · CS 기본 · CS 심화 · 직무). 직무에 맞지 않는 CS 분야는 빼고 개인 개수만큼"""
    from core import interview
    return interview.todays_questions(day, notion_qs, cs_exclude, job_question, counts)


def morning(repo, client, webhook_url: str, force: bool = False, send=discord.post, interview_questions="auto",
            notion="auto", ask=None) -> dict:
    day = today_kst()
    notion = get_notion() if notion == "auto" else notion
    apply_cache: dict = {}
    sql_problems = load_sql_problems()
    fixed_questions = None if interview_questions == "auto" else interview_questions
    notion_qs = load_notion_cs() if fixed_questions is None else None
    by_pack: dict = {}
    sent, skipped, failed = 0, 0, []

    for group in study_groups(repo, webhook_url):
      for profile in group["profiles"]:
        user_id = profile["userId"]
        try:
            if not force and repo.get_mission(user_id, day):
                skipped += 1
                continue
            from core import certs
            from core.packs import pack_id, pack_of
            from core.settings import effective
            eff = effective(profile, group["study"])
            if fixed_questions is not None:
                questions = fixed_questions
            else:  # 직무마다 맞지 않는 CS 분야를 빼고, 개인 개수만큼 뽑는다. 직무 면접 질문은 직무당 하루 한 번만 만든다
                pid, pack = pack_id(profile), pack_of(profile)
                if eff["counts"]["job"] and pid not in by_pack:
                    from core import jobq, review
                    by_pack[pid] = jobq.todays_job_question(repo, ask or review.ask_ai, pid, day)
                questions = todays_interview_questions(day, notion_qs, pack["cs_exclude"],
                                                       by_pack.get(pid) if eff["counts"]["job"] else None,
                                                       eff["counts"])
            items = build_mission(client, profile, day, sql_problems, questions, group["study"])
            from core.interview import retry_items
            retry = retry_items(repo, user_id, day, items, eff["counts"])  # 통과 못 했던 질문 다시 (하루 1개)
            if retry:
                at = max((i for i, it in enumerate(items) if it["type"] == "interview"), default=len(items) - 1) + 1
                items[at:at] = retry
            extra_items, notes = apply_extras(notion, profile, day, apply_cache)
            if "apply" in eff["habits"]:  # 1일1지원 습관이 있으면 /지원설정의 하루 목표 항목은 겹치니 뺀다
                extra_items = [it for it in extra_items if it.get("kind") != "daily"]
            items += extra_items
            notes = certs.notes(profile.get("certs") or [], day) + notes
            repo.save_mission(user_id, day, items, notes)
            view = mission_view(profile["discordId"], day, items, int(profile.get("baseLevel") or 0) or None,
                                streak=int(profile.get("streak") or 0), job=job_of(profile), notes=notes)
            message_id = send(group["webhook"], discord.mission_message(view))
            repo.set_mission_message(user_id, day, message_id)  # 푼 문제가 생기면 이 메시지를 고친다
            sent += 1
        except (SolvedAcError, OSError, KeyError) as e:
            # 한 사람이 실패해도 나머지는 계속 보낸다
            print(json.dumps({"level": "error", "user": user_id, "error": repr(e)}))
            failed.append(user_id)

    result = {"job": "morning", "date": day.isoformat(), "sent": sent, "skipped": skipped, "failed": failed}
    print(json.dumps(result))
    return result


def reroll(repo, client, webhook_url: str, edit=discord.edit) -> dict:
    """오늘 미션의 안 푼 백준 문제만 지금 추천 기준으로 바꾼다. 완료한 항목과 다른 미션은 건드리지 않고, 새 메시지도 보내지 않는다"""
    day = today_kst()
    changed, redrawn, failed = 0, 0, []
    for group in study_groups(repo, webhook_url):
        for profile in group["profiles"]:
            user_id = profile["userId"]
            try:
                mission = repo.get_mission(user_id, day)
                if not mission:
                    continue
                algo = [(i, it) for i, it in enumerate(mission["items"]) if it["type"] == "algorithm"]
                todo = [(i, it) for i, it in algo if it.get("status") != "done"]
                picks = pick_algorithm(client, profile.get("solvedHandle") or profile["bojHandle"],
                                       int(profile.get("baseLevel") or DEFAULT_LEVEL), len(algo)) if todo else []
                used = {int(it["id"]) for _, it in algo}
                for i, it in todo:  # 같은 칸(쉬움·적당·도전)의 새 문제로. 못 찾은 칸은 원래 문제를 둔다
                    new = next((p for p in picks if p["label"] == it.get("label") and p["id"] not in used), None)
                    if new:
                        used.add(new["id"])
                        changed += repo.set_mission_item(user_id, day, i, it["id"], {k: new[k] for k in ("id", "title", "level")})
                mission = repo.get_mission(user_id, day) or mission  # 그 사이 완료된 항목까지 반영해 그린다
                if mission.get("messageId"):
                    view = mission_view(profile["discordId"], day, mission["items"], int(profile.get("baseLevel") or 0) or None,
                                        streak=int(profile.get("streak") or 0), job=job_of(profile), notes=mission.get("notes"))
                    edit(group["webhook"], mission["messageId"], discord.mission_message(view))
                    redrawn += 1
            except (SolvedAcError, OSError, KeyError) as e:
                print(json.dumps({"level": "error", "user": user_id, "error": repr(e)}))
                failed.append(user_id)
    result = {"job": "reroll", "date": day.isoformat(), "changed": changed, "redrawn": redrawn, "failed": failed}
    print(json.dumps(result))
    return result


def evening(repo, webhook_url: str, now: dt.datetime | None = None, send=discord.post, notion="auto",
            solved="auto") -> dict:
    now = (now or dt.datetime.now(KST)).astimezone(KST)
    notion = get_notion() if notion == "auto" else notion
    solved = get_solvedac() if solved == "auto" else solved
    day = now.date()
    hours_left = max(1, 24 - now.hour)
    sent = 0
    for group in study_groups(repo, webhook_url):
        for profile in group["profiles"]:
            sync_applies(repo, notion, profile, day)
            sync_scrap_for(repo, notion, profile, day)
            sync_solved_for(repo, solved, profile, day)
            mission = repo.get_mission(profile["userId"], day)
            view = remind_view(profile["discordId"], (mission or {}).get("items") or [], hours_left)
            if view:
                send(group["webhook"], discord.remind_message(view))
                sent += 1
    result = {"job": "evening", "date": day.isoformat(), "sent": sent}
    print(json.dumps(result))
    return result


def judge(repo, webhook_url: str, day: dt.date | None = None, send=discord.post, notion="auto",
          solved="auto", bot="auto") -> dict:
    day = day or (today_kst() - dt.timedelta(days=1))  # 00:05에 돌면 '어제'를 판정
    notion = get_notion() if notion == "auto" else notion
    solved = get_solvedac() if solved == "auto" else solved
    judged, success = 0, 0
    for group in study_groups(repo, webhook_url):  # 결과 요약은 스터디마다 따로 (다른 스터디 결과는 안 보이게)
        rows = []
        for profile in group["profiles"]:
            sync_applies(repo, notion, profile, day)  # 밤 11시에 제출한 것도 반영
            sync_scrap_for(repo, notion, profile, day)
            sync_solved_for(repo, solved, profile, day)
            mission = repo.get_mission(profile["userId"], day)
            if not mission:
                continue
            result, done, total = judge_items(mission.get("items") or [])
            if result == "skip":
                continue
            streak, best = next_streak(profile, day, result)
            repo.set_mission_result(profile["userId"], day, result, done, total)
            repo.set_streak(profile["userId"], streak, best, day)
            if result == "success" and hasattr(repo, "add_points"):
                from core.levels import POINTS
                repo.add_points(profile["userId"], POINTS["mission_success"])
            rows.append({"discordId": profile["discordId"], "result": result, "done": done, "total": total,
                         "streak": streak})
        if rows:
            send(group["webhook"], discord.summary_message(summary_view(day, rows)))
        judged += len(rows)
        success += sum(1 for r in rows if r["result"] == "success")
    result = {"job": "judge", "date": day.isoformat(), "judged": judged, "success": success}
    update_boards(repo, day, bot)
    print(json.dumps(result))
    return result


def update_boards(repo, day: dt.date, bot="auto") -> int:
    """허브마다 🏆-랭킹 채널의 이번 주 현황표를 고친다 (그 주 첫 판정이면 새로 올림). 실패해도 판정 결과는 그대로 둔다"""
    updated = 0
    try:
        from channels import hub
        from channels.discord_bot import BotClient, DiscordError
        from core.board import board_view, week_start
        cfgs = [c for c in getattr(repo, "list_guild_configs", lambda: [])() if c.get("rankingChannelId")]
        if not cfgs:
            return 0
        bot = BotClient() if bot == "auto" else bot
        profiles, week = repo.list_profiles(), week_start(day)
    except Exception as e:
        print(json.dumps({"level": "warn", "board": repr(e)}))
        return 0
    for cfg in cfgs:
        try:
            gid, channel = cfg["guildId"], cfg["rankingChannelId"]
            msg = hub.board_message(board_view(repo, [p for p in profiles if p.get("homeGuildId") == gid], day))
            if not msg:
                continue
            old = repo.get_board_message(gid, week)
            if old:
                try:
                    bot.edit_message(channel, old, msg)
                except DiscordError as e:
                    if e.status != 404:
                        raise
                    old = None  # 누가 지웠으면 새로 올린다
            if not old:
                repo.save_board_message(gid, week, bot.send(channel, msg)["id"])
            updated += 1
        except Exception as e:
            print(json.dumps({"level": "warn", "board": repr(e)}))
    return updated


INACTIVE_DAYS = 7


def weekly(repo, today: dt.date | None = None, bot="auto") -> dict:
    """매주 월요일: 허브 스터디 중 7일 동안 아무도 미션을 하나도 끝내지 않은 곳에 경고,
    경고 뒤에도 7일 더 활동이 없으면 채널을 잠그고 종료 (체인지업처럼 손으로 정리하던 일)"""
    today = today or today_kst()
    warned, ended = [], []
    if bot == "auto":
        from channels.discord_bot import BotClient
        try:
            bot = BotClient()
        except Exception as e:  # SSM 값이 없거나 권한 문제(AWS 오류)여도 경고·종료 판정은 끝까지 한다
            print(json.dumps({"level": "warn", "weekly_bot": type(e).__name__}))
            bot = None
    rankings = 0
    if bot:  # 허브마다 🏆-랭킹에 이번 주 순위
        from channels.hub import ranking_message
        profiles = repo.list_profiles()
        for cfg in getattr(repo, "list_guild_configs", lambda: [])():
            if not cfg.get("rankingChannelId"):
                continue
            msg = ranking_message([p for p in profiles if p.get("homeGuildId") == cfg["guildId"]],
                                  f"{today.month}/{today.day} 주간")
            if msg:
                try:
                    bot.send(cfg["rankingChannelId"], msg)
                    rankings += 1
                except Exception as e:
                    print(json.dumps({"level": "warn", "ranking": repr(e)}))
    for study in repo.list_studies():
        if study.get("mode") != "hub" or study.get("status") != "active":
            continue
        members = repo.list_members(study["studyId"])
        active = False
        for m in members:
            for k in range(1, INACTIVE_DAYS + 1):
                mission = repo.get_mission(m["userId"], today - dt.timedelta(days=k))
                if mission and any(it.get("status") == "done" for it in mission.get("items") or []):
                    active = True
                    break
            if active:
                break
        if active:
            if study.get("warnedAt"):
                repo.update_study(study["studyId"], warnedAt="")
            continue
        if not study.get("warnedAt"):
            repo.update_study(study["studyId"], warnedAt=today.isoformat())
            if bot and study.get("channelId"):
                bot.send(study["channelId"], {"content": "⚠️ 지난 7일 동안 완료된 미션이 없어요. "
                                                         "다음 주 월요일까지 활동이 없으면 이 스터디는 종료되고 채널이 잠겨요.",
                                              "allowed_mentions": {"parse": []}})
            warned.append(study["studyId"])
        else:
            repo.update_study(study["studyId"], status="ended", endedAt=today.isoformat())
            if bot and study.get("channelId"):
                bot.send(study["channelId"], {"content": "⚫ 활동이 없어 스터디를 종료했어요. 기록은 남아 있어요. "
                                                         "다시 하고 싶으면 🔍 스터디 찾기·개설로 새로 시작해 주세요.",
                                              "allowed_mentions": {"parse": []}})
                bot.edit_channel(study["channelId"], name=f"종료-{study.get('name', 'study')}"[:90])
            ended.append(study["studyId"])
    result = {"job": "weekly", "warned": len(warned), "ended": len(ended), "rankings": rankings}
    print(json.dumps(result))
    return result


def handler(event, context):
    event = event or {}
    job = event.get("job")
    if job == "morning":
        from core.repo import Repo
        from core.solvedac import SolvedAcClient
        return morning(Repo(), SolvedAcClient(), os.environ["DISCORD_WEBHOOK_URL"], bool(event.get("force")))
    if job == "reroll":
        from core.repo import Repo
        from core.solvedac import SolvedAcClient
        return reroll(Repo(), SolvedAcClient(), os.environ["DISCORD_WEBHOOK_URL"])
    if job == "weekly":
        from core.repo import Repo
        return weekly(Repo())
    if job == "library":  # 수동 실행: 개발 라운지의 CS 공부 자료 글 올리기·고치기
        from channels.discord_bot import BotClient
        from core import library
        from core.repo import Repo
        return library.run(Repo(), BotClient())
    if job == "feed":
        from channels.discord_bot import BotClient
        from core import feed, news, review
        from core.repo import Repo
        repo, bot = Repo(), BotClient()

        def ask(prompt, spec):  # 최대 4번 부르므로 한 번에 24초까지만 (Lambda 제한 120초)
            return review.ask_ai(prompt, spec=spec, deadline=24)
        try:  # 기사와 기술 블로그는 서로 실패해도 영향을 주지 않는다
            posted = news.run(repo, bot, ask)
        except Exception as e:
            print(json.dumps({"level": "error", "news": repr(e)}))
            posted = 0
        return {**feed.run(repo, bot, ask), "news": posted}
    if job in ("evening", "judge"):
        from core.repo import Repo
        url = os.environ["DISCORD_WEBHOOK_URL"]
        if job == "evening":
            return evening(Repo(), url)
        day = dt.date.fromisoformat(event["date"]) if event.get("date") else None
        return judge(Repo(), url, day)
    raise ValueError(f"unknown job: {job}")
