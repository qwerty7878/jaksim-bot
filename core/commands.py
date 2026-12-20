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
                   base_url: str | None = None, guild_id: str | None = None) -> str:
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
    if guild_id:  # 서버에서 등록하면 그 서버의 스터디에 가입 (DM이면 개인 모드)
        _, role, joined = repo.join_study_for_guild(guild_id, user_id)
        if joined:
            study_line = f"\n이 서버의 스터디에 **{ROLE_LABELS.get(role, role)}**로 가입했어요."

    where = "직접 지정" if source == "manual" else "solved.ac 티어 기준"
    head = "등록 완료!" if created else "정보를 업데이트했어요."
    return (
        f"✅ {head} 백준 `{boj_id}` (solved.ac `{user['handle']}`) · 추천 기준 **{level_to_korean(base_level)}** ({where})\n"
        f"내일 아침 8시부터 오늘의 미션이 와요. 기준 티어는 `/등록`을 다시 하면서 바꿀 수 있어요.{study_line}"
    )
