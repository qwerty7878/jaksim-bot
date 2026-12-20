"""개인 미션 설정 (문제·질문 개수, 기본 습관, 기상 시각, 혼자 하기). 채널과 무관.

우선순위: 스터디 종류의 최소 기준 > 개인 설정 > 직무 팩 기본값
"""

from core.packs import pack_of

COUNT_LIMITS = {"algo": 5, "sql": 3, "personality": 2, "cs_basic": 3, "cs_advanced": 2, "job": 1}
COUNT_LABELS = {"algo": "알고리즘", "sql": "SQL", "personality": "인성 면접", "cs_basic": "CS 기본",
                "cs_advanced": "CS 심화", "job": "직무 면접"}
HABITS = {
    "wake": {"label": "기상", "emoji": "⏰"},
    "apply": {"label": "1일1지원", "emoji": "📮"},
    "exercise": {"label": "운동", "emoji": "🏃"},
    "scrap": {"label": "기사 스크랩", "emoji": "📰"},
}
DEFAULT_WAKE = "09:00"

# 스터디 종류별 최소 기준 (개인 설정이 이보다 낮으면 올린다)
KIND_MINIMUMS = {
    "coding": {"counts": {"algo": 2}},
    "interview": {"counts": {"personality": 1}, "any_of": (("cs_basic", "job"), 1)},
    "cs": {"counts": {"cs_basic": 1}},
    "routine": {"habits": ["wake", "apply"]},
}


def pack_defaults(profile: dict | None) -> dict:
    pack = pack_of(profile)
    return {"algo": 3 if pack["algorithm"] else 0, "sql": 1 if pack["sql"] else 0,
            "personality": 1 if pack["personality"] else 0, "cs_basic": 1 if pack["cs_basic"] else 0,
            "cs_advanced": 1 if pack["cs_advanced"] else 0, "job": 1 if pack["job_interview"] else 0}


def effective(profile: dict | None, study: dict | None = None) -> dict:
    """{"counts": {...}, "habits": [...], "wakeTime": "HH:MM", "minimums": {...}}"""
    p = profile or {}
    saved = p.get("settings") or {}
    counts = {**pack_defaults(p), **{k: int(v) for k, v in (saved.get("counts") or {}).items() if k in COUNT_LIMITS}}
    counts = {k: max(0, min(COUNT_LIMITS[k], v)) for k, v in counts.items()}
    habits = list(saved["habits"]) if "habits" in saved else list(HABITS)  # 처음에는 4개 모두 켜짐
    minimums: dict = {}
    rule = KIND_MINIMUMS.get((study or {}).get("kind"), {}) if (study or {}).get("status") == "active" else {}
    for k, n in rule.get("counts", {}).items():
        minimums[k] = n
        counts[k] = max(counts[k], n)
    if "any_of" in rule:
        keys, n = rule["any_of"]
        if sum(counts[k] for k in keys) < n:
            counts[keys[0]] = n
            minimums[keys[0]] = n
    for h in rule.get("habits", []):
        if h not in habits:
            habits.append(h)
        minimums[f"habit:{h}"] = 1
    return {"counts": counts, "habits": [h for h in HABITS if h in habits],
            "wakeTime": saved.get("wakeTime") or p.get("wakeTime") or DEFAULT_WAKE, "minimums": minimums}


def merge(saved: dict | None, **changes) -> dict:
    """저장된 설정에 바뀐 값만 덮어쓴다"""
    out = {**(saved or {})}
    if "counts" in changes:
        out["counts"] = {**(out.get("counts") or {}), **changes["counts"]}
    for k in ("habits", "wakeTime"):
        if k in changes:
            out[k] = changes[k]
    return out
