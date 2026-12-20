"""직무 분류와 스터디 종류. 커뮤니티마다 바꿀 수 있게 데이터로만 둔다.

큰 분류(family)는 디스코드 포럼 태그와 스터디 카테고리 단위다 (포럼 태그는 최대 20개라 직무는 태그로 쓰지 않는다).
직무(job)는 미션 팩·직무 면접 질문·스터디 추천에 쓴다.
"""

FAMILIES = {
    "dev": {"label": "개발", "emoji": "💻"},
    "biz": {"label": "기획·마케팅", "emoji": "📊"},
    "design": {"label": "디자인", "emoji": "🎨"},
    "mgmt": {"label": "경영·금융", "emoji": "💼"},
    "public": {"label": "공기업·공무원", "emoji": "🏛️"},
}

JOBS = {
    "backend": {"family": "dev", "label": "백엔드"},
    "frontend": {"family": "dev", "label": "프론트엔드"},
    "data": {"family": "dev", "label": "데이터·AI"},
    "infra": {"family": "dev", "label": "인프라·클라우드"},
    "app": {"family": "dev", "label": "앱"},
    "pm": {"family": "biz", "label": "서비스기획·PM"},
    "marketing": {"family": "biz", "label": "마케팅"},
    "md": {"family": "biz", "label": "상품기획·MD"},
    "uxui": {"family": "design", "label": "UX·UI"},
    "brand": {"family": "design", "label": "브랜드·그래픽"},
    "hr": {"family": "mgmt", "label": "경영지원·인사"},
    "finance": {"family": "mgmt", "label": "재무·회계"},
    "securities": {"family": "mgmt", "label": "금융·증권"},
    "sales": {"family": "mgmt", "label": "영업"},
    "ncs": {"family": "public", "label": "NCS(공기업)"},
    "civil": {"family": "public", "label": "공무원"},
}

KINDS = {
    "coding": {"label": "코테", "emoji": "🧮"},
    "interview": {"label": "면접", "emoji": "🎤"},
    "resume": {"label": "자소서", "emoji": "📝"},
    "routine": {"label": "루틴", "emoji": "⏰"},
    "cs": {"label": "CS", "emoji": "📘"},
    "portfolio": {"label": "포트폴리오", "emoji": "🗂️"},
}

# 예전 /시작의 '목표' 값 -> 직무 (이미 저장된 사용자 호환)
LEGACY_GOALS = {"backend": "backend", "frontend": "frontend", "dev": "backend"}


def job_of(profile: dict | None) -> str | None:
    p = profile or {}
    job = p.get("job") or LEGACY_GOALS.get(p.get("goal") or "")
    return job if job in JOBS else None


def family_of(job: str | None) -> str | None:
    return JOBS[job]["family"] if job in JOBS else None


def job_label(job: str | None) -> str:
    if job not in JOBS:
        return "미정"
    f = FAMILIES[JOBS[job]["family"]]
    return f"{f['emoji']} {f['label']} · {JOBS[job]['label']}"


def jobs_in(family: str) -> list[str]:
    return [k for k, v in JOBS.items() if v["family"] == family]
