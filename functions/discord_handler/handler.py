"""디스코드 상호작용 어댑터 (Lambda 함수 URL로 호출됨).

1. 디스코드 서명(Ed25519) 검증
2. PING(type 1) 응답 — 디스코드 포털에 URL을 등록할 때 이 검증을 통과해야 한다
3. 슬래시 명령(type 2)을 core로 넘기고 결과를 디스코드 응답 형식으로 변환

디스코드는 3초 안에 응답이 없으면 "애플리케이션이 응답하지 않았어요"를 띄운다.
그래서 /ping 외의 명령은
  (1) 바로 "생각 중…"(type 5)으로 답하고
  (2) 같은 Lambda를 비동기로 한 번 더 불러 실제 처리를 한 뒤
  (3) 디스코드 웹훅으로 "생각 중…" 메시지를 결과로 바꾼다.

같은 함수 URL의 /github 경로로는 깃허브 웹훅(백준허브 커밋)이 들어온다.
→ 오늘 미션에서 푼 문제를 ✅로 바꾸고 아침 미션 메시지를 고친다.
"""

import base64
import json
import os
import urllib.request

from nacl.exceptions import BadSignatureError
from nacl.signing import VerifyKey

from core.commands import handle_command

_VERIFY_KEY = VerifyKey(bytes.fromhex(os.environ["DISCORD_PUBLIC_KEY"]))

PING = 1
APPLICATION_COMMAND = 2
MESSAGE_COMPONENT = 3  # 버튼·선택 메뉴
MODAL_SUBMIT = 5
RESPONSE_PONG = 1
RESPONSE_MESSAGE = 4
RESPONSE_DEFERRED = 5  # "봇이 생각 중…" 표시 후 나중에 내용을 채운다
RESPONSE_DEFERRED_UPDATE = 6  # 버튼을 누른 메시지를 나중에 고친다
RESPONSE_UPDATE = 7  # 버튼을 누른 메시지를 바로 고친다
DISCORD_API = "https://discord.com/api/v10"
IMMEDIATE_COMMANDS = {"ping"}  # 외부 호출이 없어 바로 답할 수 있는 명령
FLAG_EPHEMERAL = 64  # 명령한 사람에게만 보이는 응답

# 콜드 스타트 때 한 번만 만든다. 테스트에서는 이 변수를 가짜로 바꾼다.
_deps: dict = {}


def _get_deps() -> dict:
    if not _deps:
        from core.repo import Repo
        from core.solvedac import SolvedAcClient
        notion = None
        if os.environ.get("NOTION_TOKEN"):
            from core.notion import NotionClient
            notion = NotionClient()
        _deps.update(repo=Repo(), solvedac=SolvedAcClient(timeout=2.0), notion=notion)
    return _deps


def _invoke_async(function_name: str, payload: dict) -> None:
    """같은 Lambda를 비동기(Event)로 호출. 응답을 기다리지 않는다."""
    import boto3
    boto3.client("lambda").invoke(
        FunctionName=function_name,
        InvocationType="Event",
        Payload=json.dumps(payload, ensure_ascii=False).encode(),
    )


def _edit_original(application_id: str, token: str, content) -> None:
    """'생각 중…' 메시지를 실제 결과로 바꾼다 (봇 토큰 불필요, 15분 안에만 가능). content: 문자열 또는 메시지 dict"""
    body = {"content": content} if isinstance(content, str) else \
        {k: v for k, v in content.items() if k not in ("flags",)}  # 수정할 때는 flags를 보낼 수 없다
    req = urllib.request.Request(
        f"{DISCORD_API}/webhooks/{application_id}/{token}/messages/@original",
        data=json.dumps(body, ensure_ascii=False).encode(),
        method="PATCH",
        headers={"Content-Type": "application/json", "User-Agent": "DiscordBot (daily-study-bot, 0.1)"},
    )
    urllib.request.urlopen(req, timeout=10).close()


def _run_interview_submit(job: dict, notion=None, ask=None, edit=None) -> str:
    """면접 답변 채점 -> (통과하면) 미션 메시지 수정 -> 본인에게 결과 문구"""
    import datetime as dt
    from channels import discord
    from core import interview, review
    from core.mission import KST, mission_view, today_kst

    if notion is None and os.environ.get("NOTION_TOKEN"):
        from core.notion import NotionClient
        notion = NotionClient()
    out = interview.submit_answer(job["discord_id"], job["options"].get("track", ""),
                                  job["options"].get("answer", ""), _get_deps()["repo"], notion,
                                  ask or review.ask_ai, today_kst(), dt.datetime.now(KST).isoformat())
    if out["updated"] and out.get("mission", {}).get("messageId"):
        from core.tenancy import webhook_for
        p, m = out["profile"] or {}, out["mission"]
        url = webhook_for(_get_deps()["repo"], p, os.environ.get("DISCORD_WEBHOOK_URL"))
        if url:
            view = mission_view(job["discord_id"], today_kst(), m["items"], int(p.get("baseLevel") or 0) or None,
                                streak=int(p.get("streak") or 0), notes=m.get("notes"))
            (edit or discord.edit)(url, m["messageId"], discord.mission_message(view))
    return discord.grade_message(out["view"])


def _rerender_mission(discord_id: str, edit=None) -> None:
    """오늘 미션 메시지를 저장된 상태대로 다시 그린다 (실패해도 명령 응답은 그대로)"""
    from channels import discord
    from core.mission import mission_view, today_kst
    from core.tenancy import webhook_for
    try:
        repo = _get_deps()["repo"]
        uid = repo.find_user_id_by_discord(discord_id)
        profile = repo.get_profile(uid) if uid else None
        mission = repo.get_mission(uid, today_kst()) if uid else None
        url = webhook_for(repo, profile, os.environ.get("DISCORD_WEBHOOK_URL"))
        if not (mission and mission.get("messageId") and url):
            return
        view = mission_view(discord_id, today_kst(), mission["items"], int(profile.get("baseLevel") or 0) or None,
                            streak=int(profile.get("streak") or 0), notes=mission.get("notes"))
        (edit or discord.edit)(url, mission["messageId"], discord.mission_message(view))
    except Exception as e:
        print(json.dumps({"level": "warn", "rerender": repr(e)}))


def _interview_modal(discord_id: str, track: str) -> dict:
    """오늘 질문을 찾아 입력 창에 보여 준다. 찾지 못해도 입력 창은 띄운다 (3초 제한)"""
    from channels.discord import interview_modal
    from core.interview import TRACKS, find_item
    from core.mission import today_kst
    question = None
    try:
        repo = _get_deps()["repo"]
        uid = repo.find_user_id_by_discord(discord_id)
        item = find_item(repo.get_mission(uid, today_kst()) if uid else None, track)
        question = item["title"] if item else None
    except Exception as e:
        print(json.dumps({"level": "warn", "modal_lookup": repr(e)}))
    return interview_modal(track, TRACKS[track]["label"], question)


def _onboarding(discord_id: str, note: str | None = None, family: str | None = None) -> dict:
    from channels.discord import onboarding_message
    from core.onboarding import onboarding_view
    repo = _get_deps()["repo"]
    uid = repo.find_user_id_by_discord(discord_id)
    return onboarding_message(onboarding_view(repo.get_profile(uid) if uid else None, note, family))


GUIDES = {
    "onb:github": ("🐙 **깃허브 연결**\n백준허브로 풀이를 올리는 저장소를 알려 주세요: `/깃허브 저장소:아이디/저장소이름`\n"
                   "-# 곧 버튼 한 번으로 바뀌어요 (GitHub App). 연결하면 AI 코드 리뷰와 SQL 미션이 추가돼요."),
    "onb:notion": ("📒 **노션 지원 현황 연결**\n노션 지원 현황 DB의 링크를 복사해서 `/지원설정 db주소:<링크>`\n"
                   "-# DB 페이지 `···` → `연결`에 봇 통합이 추가돼 있어야 해요. 곧 버튼 한 번으로 바뀌어요."),
}


def _ephemeral(content: str) -> dict:
    return {"type": RESPONSE_MESSAGE, "data": {"content": content, "flags": FLAG_EPHEMERAL}}


def _component(interaction: dict, base_url: str) -> dict:
    """/시작 메시지의 버튼·메뉴"""
    from core.jobs import FAMILIES, JOBS
    data, discord_id = interaction.get("data", {}), _user_id(interaction)
    cid = data.get("custom_id", "")
    value = (data.get("values") or [""])[0]
    repo = _get_deps()["repo"]

    # ── /시작 ──
    if cid == "onb:boj":
        from channels.discord import onboarding_boj_modal
        return onboarding_boj_modal()
    if cid == "onb:refresh":
        return {"type": RESPONSE_UPDATE, "data": _onboarding(discord_id)}
    if cid == "onb:family" and value in FAMILIES:
        return {"type": RESPONSE_UPDATE, "data": _onboarding(discord_id, family=value)}
    if cid == "onb:job" and value in JOBS:
        uid = repo.ensure_user(discord_id)
        repo.set_job(uid, value)
        if interaction.get("guild_id"):
            repo.set_home_guild(uid, interaction["guild_id"])
        note = f"🎯 직무를 **{JOBS[value]['label']}**(으)로 정했어요."
        return {"type": RESPONSE_UPDATE, "data": _onboarding(discord_id, note)}
    if cid in GUIDES:
        return _ephemeral(GUIDES[cid])
    if cid == "onb:mail":
        return _ephemeral(handle_command("메일연결", discord_id, {}, base_url=base_url, **_get_deps()))
    return _ephemeral("알 수 없는 버튼이에요.")


def _run_deferred(job: dict) -> dict:
    if job.get("name") == "onboard_boj":
        try:
            note = handle_command("등록", job["discord_id"], job["options"], guild_id=job.get("guild_id"), **_get_deps())
            payload = _onboarding(job["discord_id"], note)
        except Exception as e:
            print(json.dumps({"level": "error", "command": "onboard_boj", "error": repr(e)}))
            payload = "등록 중 문제가 생겼어요. `/시작`을 다시 입력해 주세요."
        _edit_original(job["application_id"], job["token"], payload)
        return {"ok": True}
    if job.get("name") == "interview_submit":
        try:
            content = _run_interview_submit(job)
        except Exception as e:
            print(json.dumps({"level": "error", "command": "interview_submit", "error": repr(e)}))
            content = "채점 중 문제가 생겼어요. 잠시 후 `/면접답변`으로 다시 제출해 주세요."
        _edit_original(job["application_id"], job["token"], content)
        return {"ok": True}
    try:
        content = handle_command(job["name"], job["discord_id"], job["options"],
                                 base_url=job.get("base_url"), guild_id=job.get("guild_id"), **_get_deps())
        if job["name"] in ("지원", "확인"):  # 다시 확인했으니 아침 미션 메시지도 맞춘다
            _rerender_mission(job["discord_id"])
    except Exception as e:  # 어떤 오류든 사용자는 결과 메시지를 받아야 한다
        print(json.dumps({"level": "error", "command": job.get("name"), "error": repr(e)}))
        content = "처리 중 문제가 생겼어요. 잠시 후 다시 시도해 주세요."
    _edit_original(job["application_id"], job["token"], content)
    return {"ok": True}


def github_push(headers: dict, body: str, repo, send_edit=None, send_post=None, enqueue=None) -> tuple[int, dict]:
    """깃허브 웹훅 처리. (HTTP 상태, 응답 본문) 을 돌려준다"""
    from channels import discord
    from core.github import mark_done, matches, paths_from_push, solved_from_paths, verify_signature
    from core.mission import KST, mission_view, today_kst
    import datetime as dt

    send_edit = send_edit or discord.edit
    send_post = send_post or discord.post
    try:
        payload = json.loads(body)
        full = payload["repository"]["full_name"].lower()
    except (ValueError, KeyError, TypeError):
        return 400, {"error": "bad payload"}

    link = repo.find_github_link(full)
    if not link:
        return 404, {"error": "repository not linked"}
    if not verify_signature(link["secret"], body.encode(), headers.get("x-hub-signature-256")):
        return 401, {"error": "invalid signature"}

    event = headers.get("x-github-event")
    if event == "ping":
        return 200, {"ok": True, "message": "connected"}
    if event != "push":
        return 200, {"ok": True, "ignored": event}

    user_id, day = link["userId"], today_kst()
    mission = repo.get_mission(user_id, day)
    if not mission:
        return 200, {"ok": True, "updated": 0}

    items = mission["items"]
    solved = solved_from_paths(paths_from_push(payload))
    if not matches(items, solved):
        return 200, {"ok": True, "updated": 0}

    before = {(it.get("source"), int(it["id"])) for it in items if it.get("status") == "done"}
    newly = mark_done(items, solved, dt.datetime.now(KST).isoformat())
    if newly:
        repo.update_mission_items(user_id, day, items)
    # 이미 체크된 문제여도 메시지는 다시 그린다 (깃허브 'Redeliver'로 복구할 수 있게)
    from core.tenancy import webhook_for
    profile = repo.get_profile(user_id) or {}
    webhook_url = webhook_for(repo, profile, os.environ.get("DISCORD_WEBHOOK_URL"))
    if webhook_url and profile.get("discordId"):
        view = mission_view(profile["discordId"], day, items, int(profile.get("baseLevel") or 0) or None,
                            streak=int(profile.get("streak") or 0), notes=mission.get("notes"))
        if mission.get("messageId"):
            send_edit(webhook_url, mission["messageId"], discord.mission_message(view))
        if newly and view["done"] == view["total"]:
            send_post(webhook_url, discord.alert_message(
                profile["discordId"], f"🎉 {{mention}} 오늘 미션 {view['total']}개를 모두 끝냈어요! 수고했어요"))

    # 새로 푼 문제마다 AI 코드 리뷰를 비동기로 (깃허브는 10초 안에 응답을 받아야 해서)
    from core.review import available_providers, solution_paths
    if enqueue and newly and profile.get("discordId") and available_providers():
        paths = paths_from_push(payload)
        sha = payload.get("after") or (payload.get("head_commit") or {}).get("id")
        for it in items:
            key = (it.get("source"), int(it["id"]))
            if it.get("status") == "done" and key in solved and key not in before:
                files = solution_paths(paths, it["source"], int(it["id"]))
                if files and sha:
                    enqueue({"repo": full, "sha": sha, "path": files[0], "discord_id": profile["discordId"],
                             "user_id": user_id,
                             "title": it["title"], "problem_id": int(it["id"]), "level": it.get("level")})
    return 200, {"ok": True, "updated": newly}


MAIL_LIMIT_PER_DAY = 40  # 메일 분류 AI 호출 한도 (코드 리뷰·면접 채점 한도와 따로 센다)
MAX_MAILS_PER_PUSH = 15


def mail_push(headers: dict, body: str, repo, enqueue) -> tuple[int, dict]:
    """Apps Script가 보낸 채용 메일 묶음. 서명만 확인하고 바로 202 (AI 분류는 비동기로)"""
    from core.github import verify_signature
    try:
        payload = json.loads(body)
        key = str(payload["key"])
        messages = payload.get("messages") or []
    except (ValueError, KeyError, TypeError):
        return 400, {"error": "bad payload"}
    link = repo.find_mail_link(key)
    if not link:
        return 404, {"error": "unknown key"}  # /메일연결을 다시 하면 예전 키는 사라진다
    if not verify_signature(link["secret"], body.encode(), headers.get("x-jaksim-signature")):
        return 401, {"error": "invalid signature"}
    msgs = [{k: str(m.get(k, ""))[:2000 if k == "body" else 300] for k in ("id", "from", "subject", "date", "body")}
            for m in messages[:MAX_MAILS_PER_PUSH] if m.get("id")]
    if msgs:
        enqueue({"user_id": link["userId"], "messages": msgs})
    return 202, {"ok": True, "accepted": len(msgs)}


def run_mail_job(job: dict, repo=None, notion=None, ask=None, rerender=None) -> dict:
    """채용 메일 분류 -> 노션 반영 -> 오늘 미션 다시 계산"""
    import datetime as dt
    from core import applications, mailparse, review
    from core.mission import KST, today_kst
    from core.notion import NotionError

    deps = _get_deps() if repo is None or notion is None else {}
    repo = repo or deps["repo"]
    notion = notion if notion is not None else deps.get("notion")
    ask = ask or review.ask_ai
    uid, day = job["user_id"], today_kst()
    profile = repo.get_profile(uid) or {}
    db = profile.get("notionApplyDbId")
    if not db or notion is None:
        return {"ok": False, "error": "notion_not_connected"}

    apps = applications.load_applications(notion, db)
    actions = []
    for m in job["messages"]:
        key = f"mail#{uid}#{m['id']}"
        if not repo.claim_once(key, ttl_days=30):
            continue  # 이미 처리한 메일 (Apps Script가 겹쳐 보내도 한 번만)
        if not repo.consume_ai_quota(uid, day, MAIL_LIMIT_PER_DAY, attr="mailCalls"):
            repo.release(key)
            break
        try:
            event = mailparse.classify(ask, m)
            if event:
                actions.append(applications.apply_mail_event(notion, db, apps, event, m.get("date") or day.isoformat()))
        except (review.ReviewError, NotionError) as e:
            repo.release(key)  # 다음 전송 때 다시 시도
            print(json.dumps({"level": "error", "mail_job": getattr(e, "code", repr(e))}))
    changed = [a for a in actions if a["action"] != "unchanged"]
    if changed:
        applications.sync_today(repo, notion, profile, day, dt.datetime.now(KST).isoformat())
        (rerender or _rerender_mission)(profile.get("discordId"))
    print(json.dumps({"level": "info", "mail_job": len(job["messages"]),
                      "actions": [{"action": a["action"], "stage": a["stage"]} for a in actions]}, ensure_ascii=False))
    return {"ok": True, "actions": actions}


def run_code_review(job: dict, send_post=None, fetch=None, ask=None, repo=None) -> dict:
    """비동기로 불려서 리뷰를 만들고 채널에 올린다.
    비동기 호출은 실패하면 AWS가 최대 2번 다시 부르므로, 같은 커밋·문제는 한 번만 리뷰한다."""
    from channels import discord
    from core import review
    from core.mission import today_kst
    from core.tenancy import ai_limit, webhook_for

    send_post = send_post or discord.post
    fetch = fetch or review.fetch_code
    ask = ask or review.ask_ai
    repo = repo or _get_deps()["repo"]
    if not repo.claim_once(f"review#{job['repo']}#{job['sha']}#{job['problem_id']}"):
        return {"ok": True, "duplicate": True}

    profile = repo.get_profile(job["user_id"]) if job.get("user_id") else None
    result, error = None, None
    language = review.language_of(job["path"])
    try:
        if profile and not repo.consume_ai_quota(job["user_id"], today_kst(), ai_limit(profile)):
            raise review.ReviewError("quota")
        code = fetch(job["repo"], job["sha"], job["path"])
        prompt = review.build_prompt(job["title"], job["problem_id"], job.get("level"), language, code)
        result = ask(prompt)
    except review.ReviewError as e:
        error = e.code
    except OSError as e:
        print(json.dumps({"level": "error", "review": "fetch", "error": repr(e)}))
        error = "fetch"
    view = review.review_view(job["discord_id"], job["title"], result, error, language, job.get("problem_id"))
    url = webhook_for(repo, profile, os.environ.get("DISCORD_WEBHOOK_URL"))
    if url:
        send_post(url, discord.review_message(view))
    return {"ok": result is not None, "error": error}


def _response(status: int, body: dict) -> dict:
    return {
        "statusCode": status,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(body, ensure_ascii=False),
    }


def _verify(headers: dict, body: str) -> bool:
    signature = headers.get("x-signature-ed25519")
    timestamp = headers.get("x-signature-timestamp")
    if not signature or not timestamp:
        return False
    try:
        _VERIFY_KEY.verify(f"{timestamp}{body}".encode(), bytes.fromhex(signature))
        return True
    except (BadSignatureError, ValueError):
        return False


def _user_id(interaction: dict) -> str:
    # 서버 안에서는 member.user, DM에서는 user 에 들어온다
    user = (interaction.get("member") or {}).get("user") or interaction.get("user") or {}
    return user.get("id", "unknown")


def handler(event, context):
    # 자기 자신이 비동기로 부른 경우 (함수 URL 요청에는 이 키가 최상위에 올 수 없다)
    if "deferred" in event:
        return _run_deferred(event["deferred"])
    if "code_review" in event:
        return run_code_review(event["code_review"])
    if "mail_job" in event:
        return run_mail_job(event["mail_job"])

    headers = {k.lower(): v for k, v in (event.get("headers") or {}).items()}
    body = event.get("body") or ""
    if event.get("isBase64Encoded"):
        body = base64.b64decode(body).decode("utf-8")

    if event.get("rawPath", "/").rstrip("/") == "/mail":
        enqueue = lambda job: _invoke_async(context.function_name, {"mail_job": job})  # noqa: E731
        return _response(*mail_push(headers, body, _get_deps()["repo"], enqueue))

    if event.get("rawPath", "/").rstrip("/") == "/github":
        enqueue = lambda job: _invoke_async(context.function_name, {"code_review": job})  # noqa: E731
        return _response(*github_push(headers, body, _get_deps()["repo"], enqueue=enqueue))

    if not _verify(headers, body):
        return _response(401, {"error": "invalid request signature"})

    interaction = json.loads(body)

    if interaction.get("type") == PING:
        return _response(200, {"type": RESPONSE_PONG})

    base_url = f"https://{(event.get('requestContext') or {}).get('domainName', '')}"

    if interaction.get("type") == MESSAGE_COMPONENT:
        return _response(200, _component(interaction, base_url))

    if interaction.get("type") == MODAL_SUBMIT:
        data = interaction.get("data", {})
        values = {c["custom_id"]: c.get("value", "") for row in data.get("components", [])
                  for c in row.get("components", [])}
        if data.get("custom_id") == "onb:boj":  # solved.ac 조회가 있어 '나중에 고치기'로 답한다
            options = {"백준아이디": values.get("boj", "").strip()}
            if values.get("tier", "").strip():
                options["기준티어"] = values["tier"].strip()
            _invoke_async(context.function_name, {"deferred": {
                "name": "onboard_boj", "discord_id": _user_id(interaction), "options": options,
                "guild_id": interaction.get("guild_id"),
                "application_id": interaction["application_id"], "token": interaction["token"],
            }})
            return _response(200, {"type": RESPONSE_DEFERRED_UPDATE})
        values["track"] = data.get("custom_id", "").split(":", 1)[-1]  # "interview:cs_basic"
        _invoke_async(context.function_name, {"deferred": {
            "name": "interview_submit", "discord_id": _user_id(interaction), "options": values,
            "application_id": interaction["application_id"], "token": interaction["token"], "base_url": base_url,
        }})
        return _response(200, {"type": RESPONSE_DEFERRED, "data": {"flags": FLAG_EPHEMERAL}})

    if interaction.get("type") == APPLICATION_COMMAND:
        data = interaction.get("data", {})
        name = data.get("name", "")
        if name == "시작":  # 저장소 조회만 해서 바로 답할 수 있다
            return _response(200, {"type": RESPONSE_MESSAGE, "data": _onboarding(_user_id(interaction))})
        if name == "면접답변":  # 입력 창은 3초 안에 바로 띄워야 해서 즉시 응답
            opts = {o["name"]: o.get("value") for o in data.get("options", [])}
            track = opts.get("종류") or "cs_basic"
            return _response(200, _interview_modal(_user_id(interaction), track))
        options = {o["name"]: o.get("value") for o in data.get("options", [])}
        if name in IMMEDIATE_COMMANDS:
            content = handle_command(name, _user_id(interaction), options)
            return _response(200, {
                "type": RESPONSE_MESSAGE,
                "data": {"content": content, "flags": FLAG_EPHEMERAL},
            })

        _invoke_async(context.function_name, {"deferred": {
            "name": name,
            "discord_id": _user_id(interaction),
            "options": options,
            "application_id": interaction["application_id"],
            "token": interaction["token"],
            "base_url": base_url,
            "guild_id": interaction.get("guild_id"),  # DM이면 None (개인 모드)
        }})
        return _response(200, {"type": RESPONSE_DEFERRED, "data": {"flags": FLAG_EPHEMERAL}})

    return _response(400, {"error": "unsupported interaction type"})
