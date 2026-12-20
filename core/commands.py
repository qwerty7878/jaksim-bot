"""채널(디스코드·슬랙·앱)과 무관한 명령 처리 로직.

디스코드 코드는 여기에 두지 않는다. 어댑터(functions/discord_handler)가
요청을 해석해 이 함수를 부르고, 결과 문자열을 각 채널 형식으로 바꿔 보낸다.
repo, solvedac 는 밖에서 넣어 준다(테스트 때 가짜로 바꾸기 위해).
"""

from core.github import normalize_repo
from core.solvedac import SolvedAcError
from core.tenancy import PLANS, ROLE_LABELS, can
from core.tiers import DEFAULT_LEVEL, level_to_korean, str_to_level

WEBHOOK_PREFIXES = ("https://discord.com/api/webhooks/", "https://discordapp.com/api/webhooks/")


def handle_command(name: str, discord_id: str, options: dict | None = None, repo=None, solvedac=None,
                   base_url: str | None = None, guild_id: str | None = None, notion=None) -> str:
    options = options or {}

    if name == "ping":
        return "pong 🏓 봇이 정상적으로 연결되어 있어요."

    if name == "등록":
        return _register(discord_id, options, repo, solvedac, guild_id)

    if name == "깃허브":
        return _link_github(discord_id, options, repo, base_url)

    if name == "스터디":
        return _study(discord_id, options, repo, guild_id)

    if name == "탈퇴":
        return _leave(discord_id, options, repo)

    if name == "지원설정":
        return _apply_settings(discord_id, options, repo, notion)

    if name == "지원":
        return _apply_status(discord_id, repo, notion)

    if name == "메일연결":
        return _mail_connect(discord_id, repo, base_url)

    if name == "확인":
        return _check_now(discord_id, repo, solvedac, notion)

    if name == "스크랩설정":
        return _scrap_settings(discord_id, options, repo, notion)

    if name == "자격증":
        return _certs(discord_id, options, repo)

    return f"아직 지원하지 않는 명령이에요: /{name}"


def _link_github(discord_id: str, options: dict, repo, base_url: str | None) -> str:
    user_id = repo.find_user_id_by_discord(discord_id)
    if not user_id:
        return "먼저 `/등록`으로 백준 아이디를 등록해 주세요."

    full = normalize_repo(str(options.get("저장소", "")))
    if not full:
        return "저장소는 `아이디/저장소이름` 또는 깃허브 주소로 입력해 주세요. 예: `qwerty7878/Algorithm`"

    owner_link = repo.find_github_link(full)
    if owner_link and owner_link["userId"] != user_id:
        return f"`{full}` 저장소는 이미 다른 사람에게 연결되어 있어요."

    secret = repo.save_github_link(user_id, full)
    hook_url = f"{(base_url or '').rstrip('/')}/github"
    return (
        f"🔗 **`{full}` 저장소를 연결했어요.** 이제 깃허브에 웹훅을 한 번만 추가하면 끝이에요.\n"
        f"1. <https://github.com/{full}/settings/hooks/new> 열기\n"
        f"2. **Payload URL**: `{hook_url}`\n"
        f"3. **Content type**: `application/json`\n"
        f"4. **Secret**: `{secret}`\n"
        f"5. **Just the push event** 그대로 두고 **Add webhook**\n"
        f"-# 웹훅 목록에 초록 체크가 뜨면 연결 완료예요. 비밀값은 나만 보이고, 다시 `/깃허브`를 하면 새로 바뀌어요."
    )


def _study(discord_id: str, options: dict, repo, guild_id: str | None) -> str:
    if not guild_id:
        return "스터디는 디스코드 서버 안에서 확인할 수 있어요."
    user_id = repo.find_user_id_by_discord(discord_id)
    study = repo.get_study_by_guild(guild_id)
    member = repo.get_membership(study["studyId"], user_id) if (study and user_id) else None
    if not member:
        return "이 서버의 스터디에 아직 가입하지 않았어요. `/등록`을 하면 자동으로 가입돼요."

    hook = str(options.get("채널웹훅") or "").strip()
    if hook:
        if not can(member["role"], "study.configure"):
            return "채널 설정은 스터디장이나 운영진만 바꿀 수 있어요."
        if hook == "해제":
            repo.set_study_webhook(study["studyId"], None)
            return "채널 설정을 지웠어요. 이제 기본 채널로 보내요."
        if not hook.startswith(WEBHOOK_PREFIXES):
            return "디스코드 채널 웹훅 주소를 넣어 주세요. (채널 설정 → 연동 → 웹후크 → URL 복사)"
        repo.set_study_webhook(study["studyId"], hook)
        return "✅ 이 스터디의 미션·결과를 그 채널로 보낼게요. 웹훅 주소는 다른 사람에게 보이지 않아요."

    members = repo.list_members(study["studyId"])
    plan = PLANS.get(study.get("plan") or "free", PLANS["free"])["label"]
    channel = "전용 채널" if study.get("webhookUrl") else "기본 채널"
    return (
        f"📚 **이 서버의 스터디**\n"
        f"- 내 역할: **{ROLE_LABELS.get(member['role'], member['role'])}**\n"
        f"- 인원: {len(members)}명 · 요금제: {plan} · 알림: {channel}\n"
        f"-# 스터디장·운영진은 `/스터디 채널웹훅:<주소>`로 알림 채널을 바꿀 수 있어요."
    )


def _apply_settings(discord_id: str, options: dict, repo, notion) -> str:
    from core.applications import load_applications
    from core.notion import NotionError, database_id_from
    user_id = repo.find_user_id_by_discord(discord_id)
    if not user_id:
        return "먼저 `/등록`을 해 주세요."
    raw_db, goal = options.get("db주소"), options.get("하루목표")
    db = None
    if raw_db:
        db = database_id_from(str(raw_db))
        if not db:
            return "노션 DB 주소를 확인해 주세요. DB 페이지에서 `링크 복사`한 주소를 그대로 넣으면 돼요."
        if notion is None:
            return "봇에 노션 연결이 아직 설정되지 않았어요. 운영자에게 알려 주세요."
        try:
            apps = load_applications(notion, db)
        except NotionError as e:
            if e.code == "not_shared":
                return ("봇이 그 DB를 볼 수 없어요. 노션 DB 페이지 오른쪽 위 `···` → `연결` → 봇 통합을 추가해 주세요.")
            if e.code == "forbidden":
                return "노션 통합에 '콘텐츠 읽기' 권한이 꺼져 있어요. 통합 설정의 기능에서 켜 주세요."
            return f"노션을 읽지 못했어요 ({e.code}). 잠시 후 다시 시도해 주세요."
    if goal is not None:
        goal = max(0, min(5, int(goal)))
    if db is None and goal is None:
        return "바꿀 값을 넣어 주세요. 예: `/지원설정 db주소:<노션 DB 링크> 하루목표:1`"
    repo.set_apply_settings(user_id, db, goal)
    parts = []
    if db:
        parts.append(f"지원 현황 DB를 연결했어요 (지원 {len(apps)}건 확인).")
        profile = repo.get_profile(user_id) or {}
        if not profile.get("notionScrapDbId"):  # 같은 페이지에 기사 스크랩 DB도 만들어 둔다 (실패해도 지원 연결은 유지)
            from core.scrap import create_db
            try:
                made = create_db(notion, db)
                repo.set_profile_fields(user_id, notionScrapDbId=made["id"])
                parts.append(f"같은 페이지에 [📰 기사 스크랩]({made['url']}) DB도 만들었어요. 여기에 쓰면 스크랩 습관이 자동 체크돼요.")
            except NotionError:
                pass
    if goal is not None:
        parts.append(f"하루 지원 목표: **{goal}곳**" if goal else "하루 지원 목표를 껐어요.")
    return "✅ " + " ".join(parts) + "\n-# 마감 3일 안의 미제출 지원은 내일 아침 미션부터 들어가요. 노션에서 '제출 여부'를 체크하면 자동 완료돼요."


def _apply_status(discord_id: str, repo, notion) -> str:
    import datetime as dt
    from core.applications import status_text, sync_today
    from core.mission import KST, today_kst
    from core.notion import NotionError
    user_id = repo.find_user_id_by_discord(discord_id)
    profile = repo.get_profile(user_id) if user_id else None
    if not profile:
        return "먼저 `/등록`을 해 주세요."
    if not profile.get("notionApplyDbId"):
        return "아직 지원 현황 DB가 연결되지 않았어요. `/지원설정 db주소:<노션 DB 링크>`로 연결해 주세요."
    if notion is None:
        return "봇에 노션 연결이 아직 설정되지 않았어요."
    try:
        out = sync_today(repo, notion, profile, today_kst(), dt.datetime.now(KST).isoformat())
    except NotionError as e:
        return f"노션을 읽지 못했어요 ({e.code}). 잠시 후 다시 시도해 주세요."
    extra = f"\n✅ 오늘 미션 {out['newly']}개를 완료로 바꿨어요." if out["newly"] else ""
    return status_text(out["apps"], today_kst()) + extra


def _certs(discord_id: str, options: dict, repo) -> str:
    from core import certdata, certs
    from core.mission import today_kst
    uid = repo.ensure_user(discord_id)
    profile = repo.get_profile(uid) or {}
    current, day = list(profile.get("certs") or []), today_kst()
    preset = options.get("종목")
    if preset:
        r = int(options["회차"]) if options.get("회차") is not None else None
        sch = certdata.schedule(str(preset), r, day, bool(options.get("실기만")))
        if not sch:
            rounds = certdata.PRESETS.get(str(preset), (None, []))[1]
            return (f"{preset} {r}회 일정이 없어요. 가능한 회차: {', '.join(map(str, rounds))}" if r is not None
                    else f"{certdata.YEAR}년 {preset} 접수가 모두 끝났어요. 다음 해 일정은 공고되면 추가돼요.")
        cert = {"name": sch["name"], "events": sch["events"], "site": sch["site"]}
        if options.get("시험일"):
            mine = certs.parse_date(str(options["시험일"]))
            if not mine or not certs.set_my_exam_date(cert, mine):
                return "시험일이 그 회차 시험 기간 안에 있지 않아요. 접수 내역의 날짜를 `2027-02-20` 형식으로 넣어 주세요."
        updated = certs.upsert(current, cert)
        repo.set_certs(uid, updated)
        return "✅ 일정을 넣었어요.\n" + certs.list_text([cert], day)
    name = str(options.get("이름") or "").strip()
    if not name:
        return certs.list_text(current, day)
    found = next((c for c in current if c["name"] == name), None)
    if options.get("삭제"):
        left = [c for c in current if c["name"] != name]
        repo.set_certs(uid, left)
        return f"🗑️ {name}을(를) 지웠어요." if found else f"{name}은(는) 등록돼 있지 않아요."
    exam = certs.parse_date(str(options.get("시험일") or ""))
    if not exam:
        return "시험일을 `2027-03-14` 형식으로 넣어 주세요."
    if exam < day:
        return "이미 지난 날짜예요. 다음 시험일을 넣어 주세요."
    if found and found.get("site"):  # 목록 시험: 기사 필기 같은 시험 기간 안에서 내 날짜만 바꾼다
        if not certs.set_my_exam_date(found, exam):
            return "그 날짜는 시험 기간 밖이에요. 회차를 바꾸려면 `종목`과 `회차`로 다시 넣어 주세요."
        repo.set_certs(uid, current)
        return "✅ 내 시험일로 디데이를 맞췄어요.\n" + certs.list_text([found], day)
    reg = certs.parse_date(str(options.get("접수시작") or "")) if options.get("접수시작") else None
    res = certs.parse_date(str(options.get("발표일") or "")) if options.get("발표일") else None
    updated = certs.upsert(current, certs.custom(name, exam, reg, res))
    repo.set_certs(uid, updated)
    return "✅ 저장했어요.\n" + certs.list_text([c for c in updated if c["name"] == name[:40]], day)


def _scrap_settings(discord_id: str, options: dict, repo, notion) -> str:
    from core.notion import NotionError, database_id_from
    from core.scrap import MIN_OWN_TEXT, create_db
    user_id = repo.find_user_id_by_discord(discord_id)
    profile = repo.get_profile(user_id) if user_id else None
    if not profile:
        return "먼저 `/시작`으로 등록해 주세요."
    if notion is None:
        return "봇에 노션 연결이 아직 설정되지 않았어요. 운영자에게 알려 주세요."
    raw = options.get("db주소")
    try:
        if raw:
            db = database_id_from(str(raw))
            if not db:
                return "노션 DB 주소를 확인해 주세요. DB 페이지에서 `링크 복사`한 주소를 그대로 넣으면 돼요."
            notion.get_database(db)  # 볼 수 있는지 확인
            url = None
        else:
            if not profile.get("notionApplyDbId"):
                return ("스크랩 DB는 지원 현황 DB와 같은 페이지에 만들어요. 먼저 `/지원설정 db주소:<링크>`로 연결하거나, "
                        "이미 쓰는 스크랩 DB가 있으면 `/스크랩설정 db주소:<링크>`로 넣어 주세요.")
            made = create_db(notion, profile["notionApplyDbId"])
            db, url = made["id"], made["url"]
    except NotionError as e:
        if e.code == "not_shared":
            return "봇이 그 DB를 볼 수 없어요. 노션 DB 페이지 오른쪽 위 `···` → `연결` → 봇 통합을 추가해 주세요."
        if e.code == "forbidden":
            return "노션 통합에 '콘텐츠 삽입' 권한이 꺼져 있어요. 통합 설정의 기능에서 켜 주세요."
        if e.code == "no_parent_page":
            return "지원 현황 DB가 페이지 안에 있지 않아서 옆에 만들 수 없어요. 스크랩 DB를 직접 만들고 `db주소`로 넣어 주세요."
        return f"노션을 처리하지 못했어요 ({e.code}). 잠시 후 다시 시도해 주세요."
    repo.set_profile_fields(user_id, notionScrapDbId=db)
    head = f"✅ [📰 기사 스크랩]({url}) DB를 만들었어요." if url else "✅ 기사 스크랩 DB를 연결했어요."
    return (f"{head}\n새 페이지에 **기사 링크**와 **요약·내 생각 {MIN_OWN_TEXT}자 이상**을 쓰면 "
            "밤 10시 · 자정 판정 때 스크랩 습관이 자동 체크돼요. 바로 반영하려면 `/확인`.\n"
            "-# 내일 아침 미션부터 '노션 스크랩 자동'으로 표시돼요.")


def _check_now(discord_id: str, repo, solvedac, notion) -> str:
    """지금 바로 solved.ac·노션을 다시 확인 (깃허브 커밋은 원래 바로 반영된다)"""
    import datetime as dt
    from core.mission import KST, today_kst
    from core.verify import sync_solved
    user_id = repo.find_user_id_by_discord(discord_id)
    profile = repo.get_profile(user_id) if user_id else None
    if not profile:
        return "먼저 `/시작`으로 등록해 주세요."
    day, now = today_kst(), dt.datetime.now(KST).isoformat()
    mission = repo.get_mission(user_id, day)
    if not mission:
        return "오늘 미션이 아직 없어요. 아침 8시에 만들어져요."
    newly = sync_solved(repo, solvedac, profile, day, now)
    scrap_reason = None
    if profile.get("notionScrapDbId") and notion is not None:
        from core.notion import NotionError
        from core.scrap import sync_scrap
        try:
            res = sync_scrap(repo, notion, profile, day, now)
            newly, scrap_reason = newly + res["newly"], res["reason"]
        except NotionError:
            pass
    if profile.get("notionApplyDbId") and notion is not None:
        from core.applications import sync_today
        from core.notion import NotionError
        try:
            newly += sync_today(repo, notion, profile, day, now)["newly"]
        except NotionError:
            pass
    mission = repo.get_mission(user_id, day)
    done = sum(1 for it in mission["items"] if it.get("status") == "done")
    head = f"✅ 새로 {newly}개를 완료로 바꿨어요." if newly else "새로 완료된 항목은 없어요."
    tip = f"\n📰 스크랩 아직: {scrap_reason}" if scrap_reason else ""
    return (f"{head} 오늘 미션 **{done}/{len(mission['items'])}**{tip}\n"
            "-# solved.ac는 채점 후 반영까지 몇 분 걸릴 수 있어요.")


def _mail_connect(discord_id: str, repo, base_url: str | None) -> str:
    import base64
    import json as _json
    user_id = repo.find_user_id_by_discord(discord_id)
    profile = repo.get_profile(user_id) if user_id else None
    if not profile:
        return "먼저 `/등록`을 해 주세요."
    if not profile.get("notionApplyDbId"):
        return "메일에서 찾은 지원 내역은 노션 지원 현황에 기록돼요. 먼저 `/지원설정 db주소:<노션 DB 링크>`로 연결해 주세요."
    key, secret = repo.save_mail_link(user_id)
    endpoint = f"{(base_url or '').rstrip('/')}/mail"
    code = base64.urlsafe_b64encode(_json.dumps({"u": endpoint, "k": key, "s": secret}).encode()).decode()
    return (
        "📧 **지메일 연결 코드** (나만 보여요 · 다시 실행하면 예전 코드는 사용할 수 없어요)\n"
        f"```\n{code}\n```\n"
        "1. <https://script.google.com> → **새 프로젝트**\n"
        "2. 받은 `gmail_to_jaksim.gs` 내용을 붙여 넣고, 맨 위 `CONNECT_CODE` 따옴표 안에 위 코드를 넣기\n"
        "3. 위쪽 함수 목록에서 **install** 선택 → **실행** → 권한 허용 (확인되지 않은 앱 경고가 나오면 고급 → 이동)\n"
        "-# 15분마다 채용 관련 메일만 골라 보내고, 봇은 회사·전형 단계만 노션에 기록해요. 메일 본문은 저장하지 않아요."
    )


def _leave(discord_id: str, options: dict, repo) -> str:
    user_id = repo.find_user_id_by_discord(discord_id)
    if not user_id:
        return "등록된 정보가 없어요."
    if str(options.get("확인") or "").strip() != "탈퇴":
        return "정말 탈퇴하려면 `확인` 칸에 **탈퇴**라고 입력해 주세요. 미션 기록·연속 기록·깃허브 연결이 모두 지워지고 되돌릴 수 없어요."
    repo.delete_user(user_id, discord_id)
    return "탈퇴를 마쳤어요. 저장된 기록을 모두 지웠어요. 깃허브 저장소의 웹훅은 직접 삭제해 주세요."


def _register(discord_id: str, options: dict, repo, solvedac, guild_id: str | None = None) -> str:
    boj_id = str(options.get("백준아이디", "")).strip()
    if not boj_id:
        return "백준 아이디를 입력해 주세요."

    try:
        user = solvedac.lookup_user(boj_id)
    except SolvedAcError as e:
        if e.code == "rate_limited":
            return "solved.ac 요청이 잠시 몰렸어요. 1분 뒤 다시 시도해 주세요."
        return f"solved.ac에 연결하지 못했어요 ({e.code}). 잠시 후 다시 시도해 주세요."

    if user is None:
        return (
            f"solved.ac에서 백준 `{boj_id}` 계정을 찾지 못했어요. "
            "solved.ac에 로그인해서 백준 계정을 연동했는지 확인해 주세요."
        )

    manual = options.get("기준티어")
    if manual:
        try:
            base_level, source = str_to_level(str(manual)), "manual"
        except ValueError as e:
            return str(e)
    else:
        base_level, source = (user["level"] or DEFAULT_LEVEL), "solvedac"

    user_id, created = repo.save_profile(discord_id, boj_id, user["handle"], base_level, source)
    study_line = ""
    if guild_id and (getattr(repo, "get_guild_config", lambda g: None)(guild_id) or {}).get("startChannelId"):
        repo.set_home_guild(user_id, guild_id)  # 허브 서버: 스터디는 🔍 스터디 찾기로 참여
        study_line = "\n이제 🔍 **스터디 찾기**로 같은 직무 스터디에 참여해 보세요."
    elif guild_id:  # 개인 서버 방식: 서버의 스터디에 가입 (DM이면 개인 모드)
        _, role, joined = repo.join_study_for_guild(guild_id, user_id)
        if joined:
            study_line = f"\n이 서버의 스터디에 **{ROLE_LABELS.get(role, role)}**로 가입했어요."

    where = "직접 지정" if source == "manual" else "solved.ac 티어 기준"
    head = "등록 완료!" if created else "정보를 업데이트했어요."
    return (
        f"✅ {head} 백준 `{boj_id}` (solved.ac `{user['handle']}`) · 추천 기준 **{level_to_korean(base_level)}** ({where})\n"
        f"내일 아침 8시부터 오늘의 미션이 와요. 기준 티어는 `/등록`을 다시 하면서 바꿀 수 있어요.{study_line}"
    )
