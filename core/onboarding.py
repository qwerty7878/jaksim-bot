"""/시작 체크리스트 데이터 (채널 무관). 디스코드는 channels/discord.py 가 버튼·메뉴로 그린다.

순서: 1) 직무  2) 백준 아이디 (알고리즘이 있는 직무만)  3) 깃허브 (개발 직무, 선택)  4) 지원 현황 (선택)
"""

from core.jobs import FAMILIES, JOBS, family_of, job_label, job_of
from core.packs import pack_of
from core.tiers import level_to_korean


def onboarding_view(profile: dict | None, note: str | None = None, family: str | None = None) -> dict:
    """family: 큰 분류를 고른 직후(직무는 아직) 직무 메뉴를 보여 주기 위한 값"""
    p = profile or {}
    job = job_of(p)
    pack = pack_of(p)
    needs_boj = bool(job) and pack["algorithm"]
    registered = bool(p.get("bojHandle"))
    steps = [{"id": "job", "required": True, "done": bool(job), "title": "직무",
              "detail": job_label(job) if job else "직무에 맞춰 미션·면접 질문·스터디 추천이 정해져요"}]
    if needs_boj or registered:
        steps.append({"id": "boj", "required": needs_boj, "done": registered, "title": "백준 아이디",
                      "detail": f"{p['bojHandle']} · {level_to_korean(int(p.get('baseLevel') or 0))}" if registered
                      else "입력하면 solved.ac에서 실력을 자동으로 맞춰요"})
    if job and pack["algorithm"]:
        steps.append({"id": "github", "required": False, "done": bool(p.get("githubRepo")),
                      "title": "깃허브 연결 (선택)",
                      "detail": f"`{p['githubRepo']}` · 커밋 자동 체크 + AI 코드 리뷰 + SQL" if p.get("githubRepo")
                      else "안 해도 solved.ac로 자동 체크돼요. 연결하면 AI 코드 리뷰와 SQL 미션이 추가돼요"})
    steps.append({"id": "apply", "required": False, "done": bool(p.get("notionApplyDbId") or p.get("mailKey")),
                  "title": "지원 현황 (선택)",
                  "detail": ("노션 연결됨" if p.get("notionApplyDbId") else "") +
                            (" · 메일 자동 기록 켜짐" if p.get("mailKey") else "")
                  if (p.get("notionApplyDbId") or p.get("mailKey"))
                  else "노션·지메일을 연결하면 지원 마감과 전형 결과를 챙기고 1일1지원을 자동 인증해요"})
    ready = all(s["done"] for s in steps if s["required"])
    shown_family = family or family_of(job)
    return {
        "title": "🚀 작심삼백일 시작하기",
        "steps": steps,
        "ready": ready,
        "registered": registered,
        "needs_boj": needs_boj,
        "has_user": bool(p.get("userId")),
        "job": job,
        "family": shown_family,
        "families": [{"value": k, "label": v["label"], "emoji": v["emoji"]} for k, v in FAMILIES.items()],
        "jobs": [{"value": k, "label": v["label"]} for k, v in JOBS.items() if v["family"] == shown_family]
        if shown_family else [],
        "algorithm": bool(job) and pack["algorithm"],
        "solo": bool(p.get("solo")),
        "note": note,
        "footer": ("준비 완료! 내일 아침 8시부터 DM으로 미션이 와요. 개수·습관은 `/설정`에서 바꿔요." if ready and p.get("solo")
                   else "준비 완료! 스터디에 참여하거나 혼자 하기를 켜면 다음 날 아침 8시부터 미션이 와요." if ready
                   else "필수 단계만 끝내면 바로 시작할 수 있어요."),
    }
