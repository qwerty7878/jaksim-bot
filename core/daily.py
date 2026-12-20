"""하루 마무리 로직: 밤 리마인드 대상 고르기, 자정 판정, 연속 기록. 채널과 무관."""

import datetime as dt

from core.mission import WEEKDAYS, boj_url, programmers_url
from core.tiers import level_to_korean


def remaining(items: list[dict]) -> list[dict]:
    return [it for it in items if it.get("status") != "done"]


def remind_view(discord_id: str, items: list[dict], hours_left: int) -> dict | None:
    """아직 남은 게 있으면 리마인드 카드, 다 했으면 None"""
    left = remaining(items)
    if not items or not left:
        return None
    rows = []
    for it in left:
        if it["type"] == "algorithm":
            rows.append({"text": it["title"], "meta": level_to_korean(it["level"]), "url": boj_url(it["id"])})
        elif it["type"] == "interview":
            from core.interview import TRACKS
            t = TRACKS.get(it.get("track"), {"emoji": "🎤", "label": "면접"})
            rows.append({"text": it["title"], "meta": f"{t['emoji']} {t['label']} · `/면접답변`", "url": None})
        elif it["type"] in ("habit", "scrap"):
            from core.settings import HABITS
            h = HABITS.get(it.get("kind") or "scrap")
            rows.append({"text": it["title"], "meta": f"{h['emoji']} 습관 · `/인증`", "url": None})
        elif it["type"] == "cert":
            rows.append({"text": it["title"], "meta": f"📜 D-{it.get('dday', '?')} · `/인증`", "url": None})
        elif it["type"] == "apply":
            from core.applications import item_meta
            from core.mission import today_kst
            rows.append({"text": it["title"], "meta": item_meta(it, today_kst()), "url": it.get("url")})
        else:
            meta = f"SQL Lv{it['level']}" if it.get("level") else "SQL"
            rows.append({"text": it["title"], "meta": meta, "url": programmers_url(it["id"])})
    return {"mention": discord_id, "left": len(left), "total": len(items), "hours_left": hours_left, "rows": rows}


def judge(items: list[dict]) -> tuple[str, int, int]:
    """(결과, 푼 개수, 전체). 미션이 비어 있으면 'skip'"""
    total = len(items)
    done = total - len(remaining(items))
    if total == 0:
        return "skip", 0, 0
    return ("success" if done == total else "fail"), done, total


def next_streak(profile: dict, day: dt.date, result: str) -> tuple[int, int]:
    """판정 결과로 새 연속 일수와 최고 기록 계산. 하루를 건너뛰었으면(미션 없던 날) 끊긴다"""
    streak, best = int(profile.get("streak") or 0), int(profile.get("bestStreak") or 0)
    last = profile.get("streakDate")
    if result == "success":
        continued = last == (day - dt.timedelta(days=1)).isoformat()
        streak = streak + 1 if continued else 1
    elif result == "fail":
        streak = 0
    return streak, max(best, streak)


def summary_view(day: dt.date, rows: list[dict]) -> dict:
    """rows: {discordId, result, done, total, streak}"""
    rows = sorted(rows, key=lambda r: (r["result"] != "success", -r["done"], -r["streak"]))
    return {
        "title": f"📊 {day.month}/{day.day} ({WEEKDAYS[day.weekday()]}) 미션 결과",
        "success": sum(1 for r in rows if r["result"] == "success"),
        "total": len(rows),
        "rows": rows,
    }
