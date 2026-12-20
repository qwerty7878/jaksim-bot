"""스터디(테넌트)·역할·요금제 규칙. 저장 방식과 무관한 순수 로직만 둔다."""

ROLES = ("owner", "admin", "member")
ROLE_LABELS = {"owner": "스터디장", "admin": "운영진", "member": "스터디원"}

# 역할별로 할 수 있는 일. 운영자(서비스 관리자)는 스터디 안의 역할이 아니라 별도 권한이다.
PERMISSIONS = {
    "study.view": {"owner", "admin", "member"},
    "study.configure": {"owner", "admin"},   # 채널, 규칙, 벌금 기준
    "study.manage_roles": {"owner"},
}

# 요금제: 결제는 아직 없고 한도만 둔다. 숫자는 운영하면서 조정한다.
PLANS = {
    "free": {"label": "무료", "ai_calls_per_day": 20},
    "pro": {"label": "프로", "ai_calls_per_day": 100},
}


def can(role: str | None, action: str) -> bool:
    return role in PERMISSIONS.get(action, set())


def ai_limit(profile: dict | None) -> int:
    plan = (profile or {}).get("plan") or "free"
    return PLANS.get(plan, PLANS["free"])["ai_calls_per_day"]


def study_groups(repo, default_webhook: str | None) -> list[dict]:
    """스케줄러용: 스터디마다 {study, profiles, webhook} 묶음을 만든다.

    - 사용자의 미션은 기본 스터디(primaryStudyId) 한 곳에만 보낸다 (같은 미션이 두 번 오지 않게).
    - 스터디에 채널 웹훅이 없으면 기본 웹훅으로 보낸다.
    - 아직 스터디가 없는 사용자는 기본 웹훅 묶음(study=None)으로 모은다 (이전 전 데이터 호환).
    """
    profiles = {p["userId"]: p for p in repo.list_profiles()}
    groups, placed = [], set()
    hub_cache: dict = {}

    def is_hub(guild_id):
        if not guild_id:
            return False
        if guild_id not in hub_cache:
            hub_cache[guild_id] = bool((getattr(repo, "get_guild_config", lambda g: None)(guild_id) or {})
                                       .get("startChannelId"))
        return hub_cache[guild_id]

    for study in repo.list_studies():
        sid = study["studyId"]
        if study.get("mode") == "hub" and study.get("status") != "active":
            continue  # 모집 중·종료된 허브 스터디는 미션을 보내지 않는다
        members = []
        for m in repo.list_members(sid):
            p = profiles.get(m["userId"])
            if p and (p.get("primaryStudyId") or sid) == sid and m["userId"] not in placed:
                members.append(p)
                placed.add(m["userId"])
        if members:
            # 허브 스터디는 자기 채널 웹훅으로만 보낸다 (운영자 기본 채널로 새지 않게)
            hook = study.get("webhookUrl") if study.get("mode") == "hub" else (study.get("webhookUrl") or default_webhook)
            groups.append({"study": study, "profiles": members, "webhook": hook})
    # 스터디가 없는 사람: 혼자 하기면 DM, 허브 서버에서 시작한 사람은 스터디에 참여할 때까지 미션 없음, 그 외는 기본 채널
    unplaced = [p for uid, p in profiles.items() if uid not in placed]
    for p in unplaced:
        if p.get("solo") and p.get("discordId"):
            groups.append({"study": None, "profiles": [p], "webhook": f"dm:{p['discordId']}"})
    rest = [p for p in unplaced if not p.get("solo") and not is_hub(p.get("homeGuildId"))]
    if rest:
        groups.append({"study": None, "profiles": rest, "webhook": default_webhook})
    return [g for g in groups if g["webhook"]]


def webhook_for(repo, profile: dict | None, default_webhook: str | None) -> str | None:
    """한 사용자의 메시지를 보낼 채널 (기본 스터디의 웹훅, 없으면 기본 웹훅)"""
    sid = (profile or {}).get("primaryStudyId")
    study = repo.get_study(sid) if sid else None
    if study and study.get("webhookUrl") and study.get("status", "active") == "active":
        return study["webhookUrl"]
    if (profile or {}).get("solo") and profile.get("discordId"):
        return f"dm:{profile['discordId']}"
    return default_webhook
