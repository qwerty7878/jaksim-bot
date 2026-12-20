"""/시작 체크리스트 데이터 (채널 무관). 디스코드는 channels/discord.py 가 버튼으로 그린다."""

from core.packs import PACKS, pack_id
from core.tiers import level_to_korean


def onboarding_view(profile: dict | None, note: str | None = None) -> dict:
    p = profile or {}
    registered = bool(p.get("bojHandle"))
    steps = [
        {"id": "boj", "required": True, "done": registered,
         "title": "백준 아이디",
         "detail": f"{p['bojHandle']} · {level_to_korean(int(p.get('baseLevel') or 0))}" if registered
         else "입력하면 solved.ac에서 실력을 자동으로 맞춰요"},
        {"id": "goal", "required": True, "done": bool(p.get("goal")),
         "title": "목표",
         "detail": PACKS[pack_id(p)]["label"] if p.get("goal") else "목표에 따라 미션 구성이 달라져요"},
        {"id": "github", "required": False, "done": bool(p.get("githubRepo")),
         "title": "깃허브 연결 (선택)",
         "detail": f"`{p['githubRepo']}` · 커밋으로 자동 체크 + AI 코드 리뷰 + SQL 미션" if p.get("githubRepo")
         else "안 해도 solved.ac로 자동 체크돼요. 연결하면 AI 코드 리뷰와 SQL 미션이 추가돼요"},
        {"id": "notion", "required": False, "done": bool(p.get("notionApplyDbId")),
         "title": "지원 현황 (선택)",
         "detail": "노션 지원 현황 연결됨" + (" · 메일 자동 기록 켜짐" if p.get("mailKey") else "")
         if p.get("notionApplyDbId") else "노션·지메일을 연결하면 지원 마감과 전형 결과를 챙겨 줘요"},
    ]
    ready = all(s["done"] for s in steps if s["required"])
    return {
        "title": "🚀 작심삼백일 시작하기",
        "steps": steps,
        "ready": ready,
        "registered": registered,
        "goal": p.get("goal"),
        "note": note,
        "footer": "준비 완료! 내일 아침 8시부터 오늘의 미션이 와요." if ready
        else "필수 2단계만 끝내면 내일 아침부터 미션이 와요.",
    }
