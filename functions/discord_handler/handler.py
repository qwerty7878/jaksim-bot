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
import time
import urllib.request

from nacl.exceptions import BadSignatureError
from nacl.signing import VerifyKey

from core.commands import handle_command
from core.jobs import job_of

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


def _run_interview_submit(job: dict, notion=None, ask=None, edit=None) -> str | dict:
    """면접 답변 채점 -> (통과하면) 미션 메시지 수정 -> 본인에게 결과 문구"""
    import datetime as dt
    from channels import discord
    from core import interview, review
    from core.mission import KST, mission_view, today_kst

    if notion is None and os.environ.get("NOTION_TOKEN"):
        from core.notion import NotionClient
        notion = NotionClient()
    idx = job["options"].get("index")
    out = interview.submit_answer(job["discord_id"], job["options"].get("track", ""),
                                  job["options"].get("answer", ""), _get_deps()["repo"], notion,
                                  ask or review.ask_ai, today_kst(), dt.datetime.now(KST).isoformat(),
                                  int(idx) if idx not in (None, "") else None)
    if out["updated"] and out.get("mission", {}).get("messageId"):
        from core.tenancy import webhook_for
        p, m = out["profile"] or {}, out["mission"]
        url = webhook_for(_get_deps()["repo"], p, os.environ.get("DISCORD_WEBHOOK_URL"))
        if url:
            view = mission_view(job["discord_id"], today_kst(), m["items"], int(p.get("baseLevel") or 0) or None,
                                streak=int(p.get("streak") or 0), job=job_of(p), notes=m.get("notes"))
            (edit or discord.edit)(url, m["messageId"], discord.mission_message(view))
    text = discord.grade_message(out["view"])
    if out["view"].get("score") is not None and not out["view"]["passed"]:  # 통과 못 한 질문에만 '해설 보기'
        from core.explain import key_options
        try:
            keys = key_options(out["item"].get("track"), out["item"].get("id"), _get_deps()["repo"])
        except Exception as e:  # 메뉴를 못 붙여도 채점 결과는 보여 준다
            print(json.dumps({"level": "warn", "explain_menu": repr(e)}))
            keys = []
        if keys:
            return {"content": text, "components": discord.explain_menu(job["discord_id"], out["item"]["id"], keys)}
    return text


def _run_explain(job: dict, ask=None) -> dict:
    """[해설 보기]에서 고른 핵심의 해설"""
    from channels.discord import explain_message
    from core import explain, review
    from core.mission import today_kst
    return explain_message(explain.request(job["discord_id"], job["qid"], job["k"], _get_deps()["repo"],
                                           ask or review.ask_ai, today_kst()))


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
                            streak=int(profile.get("streak") or 0), job=job_of(profile), notes=mission.get("notes"))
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
    "hub:verify": ("✅ **오늘 인증**\n`/인증 종류:기상 사진:<시계·잠금화면>` · `/인증 종류:운동 사진:<운동 기록>`\n"
                   "`/인증 종류:스크랩 링크:<기사 주소> 내용:<3줄 이상 요약>`\n"
                   "`/인증 종류:1일1지원 사진:<지원 완료 화면>` (지메일 연결 시 자동) · `/인증 종류:자격증 사진:<공부 흔적>`\n"
                   "-# AI가 확인하면 미션에 체크돼요. 1일1지원은 지메일을 연결하면 지원 완료 메일로 자동 인증돼요."),
}


def _settings_panel(discord_id: str, note: str | None = None) -> dict:
    from channels.discord import settings_message
    from core.settings import effective
    repo = _get_deps()["repo"]
    uid = repo.ensure_user(discord_id)
    profile = repo.get_profile(uid) or {}
    study = repo.get_study(profile["primaryStudyId"]) if profile.get("primaryStudyId") else None
    msg = settings_message({**effective(profile, study), "solo": bool(profile.get("solo")),
                            "room": bool(profile.get("myRoomUrl"))})
    if note:
        msg["content"] = note + "\n" + msg["content"]
    return msg


def _save_settings(discord_id: str, **changes) -> None:
    from core.settings import merge
    repo = _get_deps()["repo"]
    uid = repo.ensure_user(discord_id)
    repo.set_settings(uid, merge((repo.get_profile(uid) or {}).get("settings"), **changes))


def _ephemeral(content: str) -> dict:
    return {"type": RESPONSE_MESSAGE, "data": {"content": content, "flags": FLAG_EPHEMERAL}}


def _defer_job(interaction: dict, name: str, context, **extra) -> dict:
    """버튼·입력 창처럼 디스코드 API를 여러 번 부르는 작업: '생각 중…'(나만 보임)으로 답하고 비동기 처리"""
    _invoke_async(context.function_name, {"deferred": {
        "name": name, "discord_id": _user_id(interaction), "guild_id": interaction.get("guild_id"),
        "application_id": interaction["application_id"], "token": interaction["token"], **extra}})
    return {"type": RESPONSE_DEFERRED, "data": {"flags": FLAG_EPHEMERAL}}


def _display_name(interaction: dict) -> str:
    member = interaction.get("member") or {}
    user = member.get("user") or interaction.get("user") or {}
    return (member.get("nick") or user.get("global_name") or user.get("username") or "나")[:30]


def _start_welcome(interaction: dict, context) -> bool:
    """허브 서버면 역할·내 미션방 만들기를 비동기로 시작하고 True"""
    gid = interaction.get("guild_id")
    if not gid or context is None:
        return False
    cfg = _get_deps()["repo"].get_guild_config(gid)
    if not (cfg or {}).get("roles"):
        return False
    _invoke_async(context.function_name, {"deferred": {
        "name": "welcome_member", "discord_id": _user_id(interaction), "guild_id": gid,
        "display_name": _display_name(interaction),
        "application_id": interaction["application_id"], "token": interaction["token"]}})
    return True


def _component(interaction: dict, base_url: str, context=None) -> dict:
    """/시작 체크리스트와 허브(시작 채널·모집글)의 버튼·메뉴"""
    from core.jobs import FAMILIES, JOBS, family_of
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
        if _start_welcome(interaction, context):
            note += "\n⏳ 커뮤니티 입장 권한과 🗂️ 내 미션방을 만드는 중이에요…"
        return {"type": RESPONSE_UPDATE, "data": _onboarding(discord_id, note)}
    if cid in GUIDES:
        return _ephemeral(GUIDES[cid])

    # ── 미션 메시지의 면접 [답변하기] 버튼: iv:<주인 디스코드 ID>:<YYYYMMDD>:<위치> ──
    if cid.startswith("iv:"):
        from channels.discord import interview_modal
        from core.interview import TRACKS
        from core.mission import today_kst
        _, owner, ymd, idx = (cid.split(":") + ["", "", ""])[:4]
        if owner != discord_id:
            return _ephemeral("본인 미션의 질문에만 답할 수 있어요. 내 미션은 `/면접답변`으로도 답할 수 있어요.")
        if ymd != today_kst().strftime("%Y%m%d"):
            return _ephemeral("지난 미션이에요. 오늘 미션 메시지의 버튼을 눌러 주세요.")
        uid = repo.find_user_id_by_discord(discord_id)
        items = ((repo.get_mission(uid, today_kst()) if uid else None) or {}).get("items") or []
        i = int(idx) if idx.isdigit() else -1
        if not (0 <= i < len(items)) or items[i].get("type") != "interview":
            return _ephemeral("질문을 찾지 못했어요. `/면접답변`으로 답해 주세요.")
        item = items[i]
        label = TRACKS.get(item.get("track"), {"label": "면접"})["label"]
        if item.get("status") == "done":
            return _ephemeral(f"이미 통과한 질문이에요 ({item.get('score', '-')}점).")
        return interview_modal(item["track"], label, item["title"], i)

    # ── 미션 메시지의 [인증] 버튼: pf:<주인 디스코드 ID>:<YYYYMMDD>:<종류> ──
    if cid.startswith("pf:"):
        from channels.discord import proof_modal
        from core.mission import today_kst
        from core.proof import KINDS
        _, owner, ymd, kind = (cid.split(":") + ["", "", ""])[:4]
        if owner != discord_id:
            return _ephemeral("본인 미션만 인증할 수 있어요.")
        if ymd != today_kst().strftime("%Y%m%d"):
            return _ephemeral("지난 미션이에요. 오늘 미션 메시지의 버튼을 눌러 주세요.")
        if kind not in KINDS:
            return _ephemeral("인증 종류를 찾지 못했어요. `/인증`으로 해 주세요.")
        return proof_modal(kind)

    # ── 미션 메시지의 [공부하러 가기]: st:<주인 디스코드 ID>:<YYYYMMDD>. 읽기만 하므로 지난 미션도 볼 수 있다 ──
    if cid.startswith("st:"):
        import datetime as dt
        from channels.discord import study_message
        from core.study import materials
        _, owner, ymd = (cid.split(":") + ["", ""])[:3]
        if owner != discord_id:
            return _ephemeral("본인 미션의 자료만 볼 수 있어요.")
        try:
            day = dt.datetime.strptime(ymd, "%Y%m%d").date()
        except ValueError:
            return _ephemeral("미션을 찾지 못했어요.")
        uid = repo.find_user_id_by_discord(discord_id)
        found = materials(((repo.get_mission(uid, day) if uid else None) or {}).get("items") or [])
        if not found:
            return _ephemeral("이 미션에는 CS 질문이 없어요.")
        # CS 기본은 개발 라운지의 자료 글로 보낸다 (라운지를 볼 수 있는 개발 직군만. 아니면 링크를 여기서 보여 준다)
        from core.library import FAMILY, link_for
        profile = repo.get_profile(uid) or {}
        gid = interaction.get("guild_id") or profile.get("homeGuildId")
        if gid and family_of(job_of(profile)) == FAMILY:
            lib = repo.get_library(gid)
            for m in found:
                if m["track"] == "cs_basic":
                    m["lounge"] = link_for(lib, gid, m)
        return {"type": RESPONSE_MESSAGE, "data": {**study_message(found), "flags": 64}}

    # ── 채점 결과의 '해설 보기' 메뉴: ex:<주인 디스코드 ID>:<CS 기본 질문 id>, 값 = 핵심 위치 ──
    if cid.startswith("ex:"):
        _, owner, qid = (cid.split(":") + ["", ""])[:3]
        if owner != discord_id:
            return _ephemeral("본인 답변의 해설만 볼 수 있어요.")
        if not (qid.isdigit() and value.isdigit()):
            return _ephemeral("해설할 핵심을 찾지 못했어요.")
        return _defer_job(interaction, "explain", context, qid=int(qid), k=int(value))

    # ── /설정 ──
    if cid in ("set:algo", "set:sql") and value.isdigit():
        _save_settings(discord_id, counts={cid.split(":")[1]: int(value)})
        return {"type": RESPONSE_UPDATE, "data": _settings_panel(discord_id, "✅ 저장했어요.")}
    if cid == "set:habits":
        from core.settings import HABITS
        _save_settings(discord_id, habits=[v for v in (data.get("values") or []) if v in HABITS])
        return {"type": RESPONSE_UPDATE, "data": _settings_panel(discord_id, "✅ 저장했어요.")}
    if cid == "set:more":
        from channels.discord import settings_modal
        from core.settings import effective
        uid = repo.ensure_user(discord_id)
        return settings_modal(effective(repo.get_profile(uid)))
    if cid in ("set:solo", "onb:solo"):
        uid = repo.ensure_user(discord_id)
        on = not bool((repo.get_profile(uid) or {}).get("solo"))
        repo.set_solo(uid, on)
        has_room = bool((repo.get_profile(uid) or {}).get("myRoomUrl"))
        note = ("📩 DM으로 받기를 켰어요. 스터디가 없을 때는 미션이 DM으로 와요 (봇 DM을 막아 두지 마세요)." if on
                else "DM으로 받기를 껐어요." + (" 이제 🗂️ 내 미션방으로 와요." if has_room else ""))
        data_ = _settings_panel(discord_id, note) if cid == "set:solo" else _onboarding(discord_id, note)
        return {"type": RESPONSE_UPDATE, "data": data_}
    if cid == "set:refresh":
        return {"type": RESPONSE_UPDATE, "data": _settings_panel(discord_id)}
    if cid == "onb:mail":
        return _ephemeral(handle_command("메일연결", discord_id, {}, base_url=base_url, **_get_deps()))

    # ── 허브 ──
    uid = repo.find_user_id_by_discord(discord_id)
    profile = repo.get_profile(uid) if uid else None
    if cid == "hub:start":
        if job_of(profile) and not (profile or {}).get("myRoomId"):
            _start_welcome(interaction, context)  # 예전에 직무를 고른 사람도 역할·방을 받게
        return {"type": RESPONSE_MESSAGE, "data": _onboarding(discord_id)}
    if cid.startswith("feed:scrap:") and context is not None:
        return _defer_job(interaction, "feed_scrap", context, item=cid.split(":", 2)[2])
    if cid in ("hub:find", "hub:findf"):
        from channels.hub import find_message
        family = value if cid == "hub:findf" and value in FAMILIES else (family_of(job_of(profile)) or "dev")
        msg = find_message(repo, interaction.get("guild_id", ""), family, uid)
        return {"type": RESPONSE_UPDATE if cid == "hub:findf" else RESPONSE_MESSAGE, "data": msg}
    if cid == "hub:create":
        if not job_of(profile):
            return _ephemeral("먼저 🚀 **시작하기**에서 직무를 골라 주세요. 직무별로 스터디가 나뉘어요.")
        from channels.hub import create_menu
        return {"type": RESPONSE_MESSAGE, "data": create_menu(job_of(profile))}
    if cid.startswith("hub:kind:"):
        from channels.hub import create_modal
        from core.jobs import KINDS
        job = cid.split(":", 2)[2]
        if job in JOBS and value in KINDS:
            return create_modal(job, value)
    if cid.startswith("hub:join:") and context is not None:
        return _defer_job(interaction, "hub_join", context, study_id=cid.split(":", 2)[2])
    if cid.startswith("hub:go:") and context is not None:
        return _defer_job(interaction, "hub_start", context, study_id=cid.split(":", 2)[2])
    return _ephemeral("알 수 없는 버튼이에요.")


def _bot():
    from channels.discord_bot import BotClient
    return BotClient()


def _run_hub(job: dict, bot=None) -> str:
    """허브 작업 (설정 · 개설 · 참여 · 시작). 결과는 나만 보이는 문구"""
    from channels import hub
    repo = _get_deps()["repo"]
    bot = bot or _bot()
    gid, bot_id = job.get("guild_id"), job["application_id"]
    name = job["name"]
    if name == "hub_setup":
        cfg, added = hub.setup_hub(bot, repo, gid, bot_id)
        if not added:
            return f"이미 최신 구조예요 → <#{cfg['startChannelId']}>"
        # 예전에 직무를 고른 사람들: 역할과 내 미션방을 바로 준다 (최대 50명, 나머지는 시작하기를 누르면 받음)
        granted = 0
        for p in [p for p in repo.list_profiles() if p.get("homeGuildId") == gid and p.get("job")][:50]:
            try:
                granted += hub.welcome_member(bot, repo, cfg, gid, p["discordId"], "멤버")["ok"]
            except Exception as e:
                print(json.dumps({"level": "warn", "welcome_existing": repr(e)}))
        lines = "\n".join(f"- {a}" for a in added[:20])
        return (f"✅ 서버 구조를 만들었어요.\n{lines}\n"
                f"- 기존 멤버 {granted}명에게 역할과 🗂️ 내 미션방을 줬어요\n"
                f"-# 시작: <#{cfg['startChannelId']}> · 봇 역할이 @작심러보다 위에 있어야 역할을 줄 수 있어요 "
                "(서버 설정 → 역할에서 봇 역할을 위로 끌어 올리기).")
    cfg = repo.get_guild_config(gid)
    if not cfg:
        return "이 서버에는 허브가 아직 없어요. 관리자가 `/허브설정`을 먼저 해 주세요."
    uid = repo.ensure_user(job["discord_id"])
    if name == "hub_create":
        f = job["fields"]
        try:
            capacity = max(2, min(10, int(str(f.get("capacity") or "4").strip())))
        except ValueError:
            capacity = 4
        study = hub.create_recruit(bot, repo, cfg, gid, uid, {
            "name": (f.get("name") or "스터디").strip()[:40], "job": job["job"], "kind": job["kind"],
            "capacity": capacity, "period": (f.get("period") or "").strip(), "mode": (f.get("mode") or "").strip(),
            "intro": (f.get("intro") or "").strip()})
        return f"📚 모집글을 올렸어요 → <#{study['forumPostId']}>\n-# 인원이 차거나 모집글의 **시작하기**를 누르면 비공개 채널이 생겨요."
    if name == "hub_join":
        return hub.join(bot, repo, cfg, job["study_id"], uid, bot_id)
    if name == "hub_start":
        ok, msg = hub.start(bot, repo, cfg, job["study_id"], uid, bot_id)
        return f"▶️ 스터디를 시작했어요 → {msg}" if ok else msg
    return "알 수 없는 작업이에요."


def mark_proof_done(repo, uid: str, day, kind: str, now_iso: str) -> bool:
    """인증이 통과하면 오늘 미션의 같은 종류 항목을 완료로 (습관 4개 · 자격증 공부)"""
    mission = repo.get_mission(uid, day)
    for index, it in enumerate((mission or {}).get("items", [])):
        if it.get("status") == "done":
            continue
        hit = (it.get("type") == "habit" and it.get("kind") == kind) or \
              (it.get("type") == "scrap" and kind == "scrap") or (it.get("type") == "cert" and kind == "cert")
        if hit:  # 이 항목만 고쳐 쓴다 (다른 항목의 완료 기록을 덮어쓰지 않게)
            if repo.set_mission_item(uid, day, index, it.get("id"), {"status": "done", "doneAt": now_iso}):
                it.update(status="done", doneAt=now_iso)
                return True
            return False
    return False


def run_proof(job: dict, repo=None, vision=None, ask=None, download=None, now=None) -> str:
    """/인증: AI 확인 -> 기록·점수 -> 미션 체크 (서버에 글은 올리지 않고 주간 현황표에만 모인다)"""
    import datetime as dt
    from core import proof, review
    from core.levels import POINTS, level_text
    from core.mission import KST, today_kst
    from core.tenancy import ai_limit
    repo = repo or _get_deps()["repo"]
    now = now or dt.datetime.now(KST)
    day = today_kst()
    opts = job.get("options") or {}
    kind = opts.get("종류")
    if kind not in proof.KINDS:
        return "인증 종류를 골라 주세요."
    # 입력이 잘못된 경우는 AI 횟수를 쓰기 전에 돌려보낸다
    att = job.get("attachment") or {}
    url, summary = (opts.get("링크") or "").strip(), (opts.get("내용") or "").strip()
    if kind in proof.PHOTO_KINDS:
        if not att.get("url") or not str(att.get("content_type", "")).startswith("image/"):
            return "사진을 함께 올려 주세요. (`사진` 칸에 이미지 첨부)"
    else:
        if not url.startswith(("http://", "https://")):
            return "기사·블로그 링크를 `링크` 칸에 넣어 주세요."
        if len(summary) < proof.MIN_SUMMARY_CHARS:
            return f"요약을 `내용` 칸에 {proof.MIN_SUMMARY_CHARS}자 이상, 3문장 정도로 써 주세요."
    uid = repo.ensure_user(job["discord_id"])
    profile = repo.get_profile(uid) or {}
    if not repo.consume_ai_quota(uid, day, ai_limit(profile)):
        return "오늘 쓸 수 있는 AI 확인 횟수를 다 썼어요. 내일 다시 인증해 주세요."

    from core.settings import effective
    try:
        if kind in proof.PHOTO_KINDS:
            from core import vision as vision_mod
            image, mime = (download or vision_mod.download)(att["url"])
            result = (vision or vision_mod.ask_vision)(proof.PROMPTS[kind](), image, mime, proof.PHOTO_SPEC)
            ok, reason = proof.judge_wake(result, now, effective(profile)["wakeTime"]) if kind == "wake" \
                else proof.judge_photo(result)
        else:
            title = proof.fetch_title(url)
            result = (ask or review.ask_ai)(proof.scrap_prompt(url, title, summary), spec=proof.SCRAP_SPEC)
            ok, reason = proof.judge_scrap(result)
    except (review.ReviewError, OSError) as e:  # AI 실패·사진 내려받기 실패
        code = getattr(e, "code", type(e).__name__)
        # 사진 문제는 크기·형식을 함께 남긴다 (사진 주소는 남기지 않는다)
        detail = {"detail": str(e)[:200]} if code in ("too_large", "bad_image") else {}
        print(json.dumps({"level": "error", "proof": code, **detail}, ensure_ascii=False))
        repo.refund_ai_quota(uid, day)  # 확인을 못 했으니 하루 횟수를 돌려준다
        if detail:  # 같은 사진을 다시 올려도 실패하므로 '잠시 후 다시'라고 하지 않는다
            return "이 사진은 열 수 없어요. 화면을 캡처한 사진이나 다른 사진으로 올려 주세요."
        return "AI 확인 중 문제가 생겼어요. 잠시 후 다시 인증해 주세요."
    if not ok:
        return f"❌ 인증되지 않았어요: {reason}"

    if not repo.record_verify(uid, day, kind, {"reason": reason[:200]}):
        return "✅ 확인됐어요. 다만 오늘 같은 종류의 인증은 이미 기록돼 있어요."
    points = repo.add_points(uid, POINTS["verify"])
    if mark_proof_done(repo, uid, day, kind, now.isoformat()):
        _rerender_mission(job["discord_id"])
    return f"✅ **{proof.KINDS[kind]['label']} 인증 완료**\n-# +{POINTS['verify']}점 · {level_text(points)}"


def _run_deferred(job: dict) -> dict:
    if job.get("name", "").startswith("hub_") or job.get("name") == "proof":
        started = time.monotonic()
        try:
            content = run_proof(job) if job["name"] == "proof" else _run_hub(job)
        except Exception as e:
            print(json.dumps({"level": "error", "command": job.get("name"), "error": repr(e)}))
            content = "처리 중 문제가 생겼어요. 잠시 후 다시 시도해 주세요. (봇 권한: 채널·웹후크·스레드 관리가 필요해요)"
        _edit_original(job["application_id"], job["token"], content)
        print(json.dumps({"level": "info", "command": job["name"], "total_s": round(time.monotonic() - started, 1)}))
        return {"ok": True}
    if job.get("name") == "welcome_member":  # 직무 선택 뒤: 역할 + 내 미션방 -> 시작하기 화면에 결과 표시
        from channels import hub
        note = None
        try:
            cfg = _get_deps()["repo"].get_guild_config(job["guild_id"]) or {}
            out = hub.welcome_member(_bot(), _get_deps()["repo"], cfg, job["guild_id"], job["discord_id"],
                                     job.get("display_name") or "나")
            if out["ok"]:
                note = "✅ 커뮤니티·스터디·직군 라운지가 열렸어요." + (
                    f"\n🗂️ 내 미션방 → <#{out['room']}> (나와 봇만 보여요)" if out.get("room") else "")
        except Exception as e:
            print(json.dumps({"level": "error", "command": "welcome_member", "error": repr(e)}))
            note = "⚠️ 입장 권한을 주지 못했어요. 운영진에게 봇 역할 순서(봇 역할이 @작심러보다 위)를 확인해 달라고 알려 주세요."
        if note:
            try:
                _edit_original(job["application_id"], job["token"], _onboarding(job["discord_id"], note))
            except Exception as e:
                print(json.dumps({"level": "warn", "welcome_member_edit": repr(e)}))
        return {"ok": True}
    if job.get("name") == "feed_scrap":
        from core.feed import scrap_to_notion
        try:
            deps = _get_deps()
            content = scrap_to_notion(deps["repo"], deps.get("notion"), job["discord_id"], job["item"])
        except Exception as e:
            print(json.dumps({"level": "error", "command": "feed_scrap", "error": repr(e)}))
            content = "스크랩 중 문제가 생겼어요. 잠시 후 다시 눌러 주세요."
        _edit_original(job["application_id"], job["token"], content)
        return {"ok": True}
    if job.get("name") == "onboard_boj":
        try:
            note = handle_command("등록", job["discord_id"], job["options"], guild_id=job.get("guild_id"), **_get_deps())
            payload = _onboarding(job["discord_id"], note)
        except Exception as e:
            print(json.dumps({"level": "error", "command": "onboard_boj", "error": repr(e)}))
            payload = "등록 중 문제가 생겼어요. `/시작`을 다시 입력해 주세요."
        _edit_original(job["application_id"], job["token"], payload)
        return {"ok": True}
    if job.get("name") == "explain":
        try:
            content = _run_explain(job)
        except Exception as e:
            print(json.dumps({"level": "error", "command": "explain", "error": repr(e)}))
            content = "해설을 만드는 중 문제가 생겼어요. 잠시 후 다시 눌러 주세요."
        _edit_original(job["application_id"], job["token"], content)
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
    from core.github import mark_done, matches, paths_from_push, problem_key, solved_from_paths, verify_signature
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

    before = {problem_key(it) for it in items if it.get("status") == "done"} - {None}
    import copy
    from core.mission import save_item_changes
    snapshot = copy.deepcopy(items)
    newly = mark_done(items, solved, dt.datetime.now(KST).isoformat())
    if newly:
        # 푼 문제 항목만 고쳐 쓰고, 메시지는 다른 요청이 바꾼 항목까지 담은 최신 미션으로 그린다
        save_item_changes(repo, user_id, day, snapshot, items)
        mission = repo.get_mission(user_id, day) or mission
        items = mission["items"]
    # 이미 체크된 문제여도 메시지는 다시 그린다 (깃허브 'Redeliver'로 복구할 수 있게)
    from core.tenancy import webhook_for
    profile = repo.get_profile(user_id) or {}
    webhook_url = webhook_for(repo, profile, os.environ.get("DISCORD_WEBHOOK_URL"))
    if webhook_url and profile.get("discordId"):
        view = mission_view(profile["discordId"], day, items, int(profile.get("baseLevel") or 0) or None,
                            streak=int(profile.get("streak") or 0), job=job_of(profile), notes=mission.get("notes"))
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
            key = problem_key(it)
            if key and it.get("status") == "done" and key in solved and key not in before:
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


RETRY_WAIT_SECONDS = 15


def run_mail_job(job: dict, repo=None, notion=None, ask=None, rerender=None, sleep=None) -> dict:
    """채용 메일 분류 -> 노션 반영 -> 오늘 미션 다시 계산"""
    import datetime as dt
    from core import applications, mailparse, review
    from core.mission import KST, today_kst
    from core.notion import NotionError

    deps = _get_deps() if repo is None or notion is None else {}
    repo = repo or deps["repo"]
    notion = notion if notion is not None else deps.get("notion")
    ask = ask or review.ask_ai
    import time
    sleep = sleep or time.sleep
    uid, day = job["user_id"], today_kst()
    profile = repo.get_profile(uid) or {}
    db = profile.get("notionApplyDbId")
    if not db or notion is None:
        return {"ok": False, "error": "notion_not_connected"}

    apps = applications.merge_mail_days(applications.load_applications(notion, db), repo.get_apply_days(uid))
    with_applied = bool(profile.get("applyDateProp"))
    if not with_applied:  # 처음 한 번: 지원 현황 DB에 '지원일' 속성을 추가해 둔다
        try:
            notion.update_database(db, {applications.PROPS["applied"]: {"date": {}}})
            repo.set_profile_fields(uid, applyDateProp=True)
            with_applied = True
        except NotionError as e:
            print(json.dumps({"level": "warn", "apply_date_prop": e.code}))
    columns = set(notion.get_database(db).get("properties") or {}) or None  # 사용자가 지운 열에는 쓰지 않는다
    actions = []
    busy_streak = 0
    for m in job["messages"]:
        key = f"mail#{uid}#{m['id']}"
        if not repo.claim_once(key, ttl_days=30):
            continue  # 이미 처리한 메일 (Apps Script가 겹쳐 보내도 한 번만)
        if not repo.consume_ai_quota(uid, day, MAIL_LIMIT_PER_DAY, attr="mailCalls"):
            repo.release(key)
            break
        try:
            try:
                event = mailparse.classify(ask, m)
            except review.ReviewError as e:
                if e.code not in ("rate_limited", "busy", "timeout"):
                    raise
                sleep(RETRY_WAIT_SECONDS)  # AI가 바쁘면 잠깐 쉬고 한 번 더
                event = mailparse.classify(ask, m)
            busy_streak = 0
            if event:
                mail_date = m.get("date") or day.isoformat()
                action = applications.apply_mail_event(notion, db, apps, event, mail_date, with_applied, columns,
                                                       save_day=lambda pid, d: repo.save_apply_day(uid, pid, d))
                action["kind"] = event["kind"]
                mail_day = applications._date(mail_date)
                action["mailDay"] = mail_day.isoformat() if mail_day else None  # Lambda 응답이 되므로 JSON으로 바꿀 수 있는 값만
                actions.append(action)
        except (review.ReviewError, NotionError) as e:
            repo.release(key)  # 다음 전송 때 다시 시도
            repo.refund_ai_quota(uid, day, attr="mailCalls")  # 실패한 시도는 하루 한도에서 빼 준다
            print(json.dumps({"level": "error", "mail_job": getattr(e, "code", repr(e))}))
            if getattr(e, "code", "") in ("rate_limited", "busy", "timeout"):
                busy_streak += 1
                if busy_streak >= 2:  # 계속 막히면 나머지는 다음 전송으로 미룬다 (AI에 요청을 몰지 않게)
                    break
    changed = [a for a in actions if a["action"] != "unchanged"]
    # 오늘 받은 지원 완료 메일만 오늘 1일1지원으로 센다. 이미 표에 있던 회사여도 세고, 백필로 들어온 지난 메일은 기록만
    applied_today = any(a["kind"] == "applied" and a["mailDay"] == day.isoformat() for a in actions)
    if applied_today:
        _auto_apply_proof(repo, profile, day)
    if changed or applied_today:
        applications.sync_today(repo, notion, profile, day, dt.datetime.now(KST).isoformat())
        (rerender or _rerender_mission)(profile.get("discordId"))
    print(json.dumps({"level": "info", "mail_job": len(job["messages"]),
                      "actions": [{"action": a["action"], "stage": a["stage"]} for a in actions]}, ensure_ascii=False))
    return {"ok": True, "actions": actions}


def _auto_apply_proof(repo, profile: dict, day) -> None:
    """지원 완료 메일 = 1일1지원 인증 (스크린샷 필요 없음). 하루 한 번"""
    from core.levels import POINTS
    import datetime as _dt
    uid = profile["userId"]
    if mark_proof_done(repo, uid, day, "apply", _dt.datetime.now(_dt.timezone.utc).isoformat()):
        _rerender_mission(profile.get("discordId"))
    if not repo.record_verify(uid, day, "apply", {"source": "mail"}):
        return
    repo.add_points(uid, POINTS["apply"])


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
    result, error, charged = None, None, False
    language = review.language_of(job["path"])
    try:
        if profile and not repo.consume_ai_quota(job["user_id"], today_kst(), ai_limit(profile)):
            raise review.ReviewError("quota")
        charged = bool(profile)
        code = fetch(job["repo"], job["sha"], job["path"])
        prompt = review.build_prompt(job["title"], job["problem_id"], job.get("level"), language, code)
        result = ask(prompt)
    except review.ReviewError as e:
        error = e.code
    except OSError as e:
        print(json.dumps({"level": "error", "review": "fetch", "error": repr(e)}))
        error = "fetch"
    if charged and result is None:
        repo.refund_ai_quota(job["user_id"], today_kst())  # 리뷰를 못 만들었으면 하루 횟수를 돌려준다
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
        return _response(200, _component(interaction, base_url, context))

    if interaction.get("type") == MODAL_SUBMIT:
        data = interaction.get("data", {})
        from channels.discord import modal_values
        values = modal_values(data)
        if data.get("custom_id") == "set:numbers":  # /설정 면접 개수·기상 시각
            from core.proof import minutes
            from core.settings import COUNT_LIMITS
            counts, bad = {}, []
            for k in ("personality", "cs_basic", "cs_advanced", "job"):
                v = (values.get(k) or "").strip()
                if v.isdigit() and int(v) <= COUNT_LIMITS[k]:
                    counts[k] = int(v)
                else:
                    bad.append(k)
            wake = (values.get("wake") or "").strip()
            changes = {"counts": counts}
            if minutes(wake) is not None:
                changes["wakeTime"] = f"{minutes(wake) // 60:02d}:{minutes(wake) % 60:02d}"
            else:
                bad.append("wake")
            _save_settings(_user_id(interaction), **changes)
            note = "✅ 저장했어요." + (" 범위를 벗어난 값은 바꾸지 않았어요." if bad else "")
            return _response(200, {"type": RESPONSE_UPDATE, "data": _settings_panel(_user_id(interaction), note)})
        if data.get("custom_id", "").startswith("hub:new:"):  # 스터디 개설 입력 창
            _, _, job_id, kind = data["custom_id"].split(":", 3)
            return _response(200, _defer_job(interaction, "hub_create", context, job=job_id, kind=kind,
                                             fields={k: values.get(k, "") for k in ("name", "capacity", "period", "mode", "intro")}))
        if data.get("custom_id", "").startswith("proof:"):  # 미션의 [인증] 버튼에서 연 입력 창
            files = (data.get("resolved") or {}).get("attachments") or {}
            att = files.get(str((values.get("photo") or [""])[0]))
            return _response(200, _defer_job(
                interaction, "proof", context,
                options={"종류": data["custom_id"].split(":", 1)[1], "링크": values.get("link", ""), "내용": values.get("summary", "")},
                attachment={"url": att.get("url"), "content_type": att.get("content_type")} if att else None))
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
        parts = data.get("custom_id", "").split(":")  # "interview:cs_basic" 또는 버튼에서 온 "interview:cs_basic:3"
        values["track"] = parts[1] if len(parts) > 1 else ""
        values["index"] = parts[2] if len(parts) > 2 else None
        _invoke_async(context.function_name, {"deferred": {
            "name": "interview_submit", "discord_id": _user_id(interaction), "options": values,
            "application_id": interaction["application_id"], "token": interaction["token"], "base_url": base_url,
        }})
        return _response(200, {"type": RESPONSE_DEFERRED, "data": {"flags": FLAG_EPHEMERAL}})

    if interaction.get("type") == APPLICATION_COMMAND:
        data = interaction.get("data", {})
        name = data.get("name", "")
        if name == "허브설정":
            from channels.discord_bot import is_admin
            if not is_admin((interaction.get("member") or {}).get("permissions")):
                return _response(200, _ephemeral("허브 설정은 서버 관리자(서버 관리 권한)만 할 수 있어요."))
            return _response(200, _defer_job(interaction, "hub_setup", context))
        if name == "인증":
            opts = {o["name"]: o.get("value") for o in data.get("options", [])}
            att_id = opts.pop("사진", None)
            att = ((data.get("resolved") or {}).get("attachments") or {}).get(str(att_id)) if att_id else None
            return _response(200, _defer_job(interaction, "proof", context, options=opts,
                                             attachment={"url": att.get("url"), "content_type": att.get("content_type")}
                                             if att else None))
        if name == "설정":  # 저장소 조회만 해서 바로 답할 수 있다
            return _response(200, {"type": RESPONSE_MESSAGE, "data": _settings_panel(_user_id(interaction))})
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
