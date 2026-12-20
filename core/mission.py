"""하루 미션 만들기와 메시지 문구. 채널과 무관하게 텍스트만 만든다."""

import datetime as dt

from core.recommend import load_sql_problems, pick_algorithm, pick_sql
from core.tiers import DEFAULT_LEVEL, level_to_korean

KST = dt.timezone(dt.timedelta(hours=9))  # 한국은 서머타임이 없어 고정 오프셋으로 충분
WEEKDAYS = "월화수목금토일"


def today_kst() -> dt.date:
    return dt.datetime.now(KST).date()


def boj_url(problem_id: int) -> str:
    return f"https://www.acmicpc.net/problem/{problem_id}"


def programmers_url(problem_id: int) -> str:
    return f"https://school.programmers.co.kr/learn/courses/30/lessons/{problem_id}"


def build_mission(client, profile: dict, day: dt.date, sql_problems: list[dict] | None = None,
                  interview_questions: list[dict] | None = None) -> list[dict]:
    from core.packs import pack_of
    pack = pack_of(profile)
    base_level = int(profile.get("baseLevel") or DEFAULT_LEVEL)
    # 깃허브(백준허브)를 연결했으면 커밋으로, 아니면 solved.ac '맞은 문제'로 확인한다
    algo_verifier = "github_commit" if profile.get("githubRepo") else "solvedac"
    items = [
        {
            "type": "algorithm",
            "source": "boj",
            "id": p["id"],
            "title": p["title"],
            "level": p["level"],
            "label": p["label"],
            "verifier": algo_verifier,
            "status": "todo",
        }
        for p in (pick_algorithm(client, profile.get("solvedHandle") or profile["bojHandle"], base_level)
                  if pack["algorithm"] and profile.get("bojHandle") else [])
    ]

    # SQL(프로그래머스)은 공개 API가 없어 깃허브 커밋으로만 확인할 수 있다 -> 깃허브 연결한 사람만
    sql = pick_sql(sql_problems if sql_problems is not None else load_sql_problems(), day) \
        if pack["sql"] and profile.get("githubRepo") else None
    if sql:
        items.append({
            "type": "sql",
            "source": "programmers",
            "id": sql["id"],
            "title": sql["title"],
            "level": sql.get("level"),
            "label": "SQL",
            "verifier": "github_commit",
            "status": "todo",
        })

    track_on = {"personality": pack["personality"], "cs_basic": pack["cs_basic"],
                "cs_advanced": pack["cs_advanced"], "job": pack["job_interview"]}
    for q in interview_questions or []:  # 인성 · CS 기본 · CS 심화 · 직무 면접 (직무 팩에 켜진 것만)
        if not track_on.get(q["track"], False):
            continue
        source = {"cs_advanced": "notion", "job": "ai"}.get(q["track"], "bank")
        items.append({"type": "interview", "source": source, **q, "label": q["track"], "verifier": "ai_grade",
                      "status": "todo"})

    if pack["scrap"]:  # 경제신문·기술 블로그 스크랩: /인증 종류:스크랩 (AI가 요약 확인)
        items.append({"type": "scrap", "id": f"scrap-{day.isoformat()}", "title": "신문·블로그 스크랩 1건",
                      "verifier": "scrap_ai", "status": "todo"})
    return items


def progress_bar(done: int, total: int) -> str:
    return "▰" * done + "▱" * (total - done)


def time_left_text(now: dt.datetime) -> str:
    """오늘 23:59까지 남은 시간 (KST)"""
    now = now.astimezone(KST)
    end = now.replace(hour=23, minute=59, second=59, microsecond=0)
    minutes = max(0, int((end - now).total_seconds() // 60))
    if minutes >= 60:
        return f"{minutes // 60}시간 남음"
    return f"{minutes}분 남음" if minutes else "마감"


def mission_view(discord_id: str, day: dt.date, items: list[dict], base_level: int | None = None,
                 now: dt.datetime | None = None, streak: int = 0, notes: list[str] | None = None) -> dict:
    """채널과 무관한 '미션 카드' 데이터. 디스코드·슬랙·앱이 각자 모양으로 그린다."""
    now = now or dt.datetime.now(KST)
    done = sum(1 for it in items if it.get("status") == "done")
    rows = []
    for it in items:
        if it["type"] == "algorithm":
            rows.append({"text": it["title"], "meta": level_to_korean(it["level"]),
                         "url": boj_url(it["id"]), "done": it.get("status") == "done"})
        elif it["type"] == "interview":
            from core.interview import TRACKS
            t = TRACKS.get(it.get("track"), {"emoji": "🎤", "label": "면접"})
            is_done = it.get("status") == "done"  # 'done'(완료 개수)을 덮어쓰지 않게 다른 이름을 쓴다
            meta = f"{t['emoji']} {t['label']}" + (f" · {it['score']}점" if is_done and it.get("score") is not None
                                                  else " · `/면접답변`")
            rows.append({"text": it["title"], "meta": meta, "url": None, "done": is_done})
        elif it["type"] == "scrap":
            rows.append({"text": it["title"], "meta": "📰 스크랩 · `/인증`", "url": None,
                         "done": it.get("status") == "done"})
        elif it["type"] == "apply":
            from core.applications import item_meta
            rows.append({"text": it["title"], "meta": item_meta(it, day), "url": it.get("url"),
                         "done": it.get("status") == "done"})
        elif it["type"] == "sql":
            rows.append({"text": it["title"], "meta": f"SQL Lv{it['level']}" if it.get("level") else "SQL",
                         "url": programmers_url(it["id"]), "done": it.get("status") == "done"})
    return {
        "mention": discord_id,
        "title": f"📅 {day.month}/{day.day} ({WEEKDAYS[day.weekday()]}) 오늘의 미션",
        "progress_bar": progress_bar(done, len(items)),
        "done": done,
        "total": len(items),
        "time_left": time_left_text(now),
        "rows": rows,
        "empty": None if items else "오늘은 추천할 문제를 찾지 못했어요. `/등록`으로 백준 아이디와 기준 티어를 확인해 주세요.",
        "streak": streak,
        "notes": list(notes or []),  # 미션은 아니지만 알려 줄 것 (예: 면접 진행 중인 회사)
        "footer": "풀면 자동 체크 · 면접은 `/면접답변`, 스크랩·기상은 `/인증` · 바로 확인은 `/확인`"
                  + (f" · 추천 기준 {level_to_korean(base_level)}" if base_level else ""),
    }


def format_mission(discord_id: str, day: dt.date, items: list[dict]) -> str:
    lines = [f"📅 **{day.month}/{day.day} ({WEEKDAYS[day.weekday()]}) 오늘의 미션** <@{discord_id}> — 0/{len(items)}"]
    for it in items:
        if it["type"] == "algorithm":
            lines.append(
                f"☐ [{it['label']}] 백준 {it['id']} {it['title']} ({level_to_korean(it['level'])}) <{boj_url(it['id'])}>"
            )
        elif it["type"] == "sql":
            lines.append(f"☐ [SQL] 프로그래머스 {it['title']} <{programmers_url(it['id'])}>")
    if not items:
        lines.append("오늘은 추천할 문제를 찾지 못했어요. 백준 아이디와 기준 티어를 확인해 주세요.")
    return "\n".join(lines)
