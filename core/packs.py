"""목표별 미션 팩. /시작에서 고른 목표에 따라 미션 구성이 달라진다.

개발 외 목표(자격증, 공무원, 어학)는 문제 은행과 인증 방식이 준비되면 여기에 추가한다.
"""

PACKS = {
    "backend": {"label": "개발 취준 · 백엔드", "emoji": "🖥️", "sql": True, "cs_exclude": []},
    "frontend": {"label": "개발 취준 · 프론트엔드", "emoji": "🎨", "sql": False,
                 "cs_exclude": ["자바", "Spring", "스프링", "Persistence"]},
    "dev": {"label": "개발 취준 · 기타", "emoji": "🧩", "sql": True, "cs_exclude": []},
}
DEFAULT_PACK = "backend"


def pack_id(profile: dict | None) -> str:
    g = (profile or {}).get("goal")
    return g if g in PACKS else DEFAULT_PACK


def pack_of(profile: dict | None) -> dict:
    return PACKS[pack_id(profile)]


def excluded(category: str, pack: dict) -> bool:
    return any(k in (category or "") for k in pack["cs_exclude"])
