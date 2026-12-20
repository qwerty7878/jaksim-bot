"""직무별 미션 팩. /시작에서 고른 직무에 따라 미션 구성이 달라진다.

모듈
  algorithm : 백준 3문제 (solved.ac 추천)        sql       : 프로그래머스 SQL (깃허브 연결 시)
  personality: 인성 면접                           cs_basic  : CS 기본 질문 (cs_exclude 분야 제외)
  cs_advanced: 노션 매일메일 CS 심화                job_interview: 직무 면접 질문 (AI가 직무별로 생성)
  scrap     : 경제신문·기술 블로그 스크랩 (/인증 종류:스크랩 + AI 확인)
"""

from core.jobs import family_of, job_of

DEV = {"algorithm": True, "sql": True, "personality": True, "cs_basic": True, "cs_advanced": True,
       "job_interview": False, "scrap": False, "cs_exclude": []}
NON_DEV = {"algorithm": False, "sql": False, "personality": True, "cs_basic": False, "cs_advanced": False,
           "job_interview": True, "scrap": True, "cs_exclude": []}

# 직무별로 기본값을 덮어쓴다
JOB_PACKS = {
    "backend": {**DEV},
    "frontend": {**DEV, "sql": False, "cs_exclude": ["자바", "Spring", "스프링", "Persistence"]},
    "data": {**DEV, "job_interview": True},
    "infra": {**DEV, "sql": False, "job_interview": True},
    "app": {**DEV, "sql": False, "cs_exclude": ["Spring", "스프링", "Persistence"]},
}
FAMILY_PACKS = {"biz": NON_DEV, "design": {**NON_DEV, "scrap": False}, "mgmt": NON_DEV,
                "public": {**NON_DEV, "job_interview": False}}
DEFAULT_PACK = "backend"


def pack_id(profile: dict | None) -> str:
    return job_of(profile) or DEFAULT_PACK


def pack_of(profile: dict | None) -> dict:
    job = pack_id(profile)
    if job in JOB_PACKS:
        return JOB_PACKS[job]
    return FAMILY_PACKS.get(family_of(job), DEV)


def excluded(category: str, pack: dict) -> bool:
    return any(k in (category or "") for k in pack["cs_exclude"])
