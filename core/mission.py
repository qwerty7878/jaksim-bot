"""하루 미션 만들기와 메시지 문구. 채널과 무관하게 텍스트만 만든다."""

import datetime as dt
import json

from core.recommend import load_sql_problems, pick_algorithm, pick_sql
from core.tiers import DEFAULT_LEVEL, level_to_korean

KST = dt.timezone(dt.timedelta(hours=9))  # 한국은 서머타임이 없어 고정 오프셋으로 충분
WEEKDAYS = "월화수목금토일"
COMMON_TYPES = {"habit", "scrap", "cert", "apply"}  # 직무와 상관없는 공통 미션. 나머지는 직무 미션


def save_item_changes(repo, user_id: str, day: dt.date, before: list[dict], after: list[dict]) -> int:
    """바뀐 항목의 바뀐 칸만 저장한다 (목록 전체를 덮어쓰지 않음).
    같은 때 다른 요청(커밋 웹훅·인증·채점 등)이 다른 항목을 완료해도 그 기록이 지워지지 않는다.
    before: 바꾸기 전 항목 복사본, after: 바꾼 뒤 항목. 저장에 성공한 항목 수를 돌려준다"""
    saved = 0
    for i, (b, a) in enumerate(zip(before, after)):
        changed = {k: v for k, v in a.items() if b.get(k) != v}
        if not changed:
            continue
        if repo.set_mission_item(user_id, day, i, a.get("id"), changed):
            saved += 1
        else:  # 그 사이 미션이 다시 만들어져 자리가 바뀐 경우
            print(json.dumps({"level": "warn", "mission_item": "moved", "user": user_id, "index": i}))
    return saved


def today_kst() -> dt.date:
    return dt.datetime.now(KST).date()


def boj_url(problem_id: int) -> str:
    return f"https://www.acmicpc.net/problem/{problem_id}"


def programmers_url(problem_id: int) -> str:
    return f"https://school.programmers.co.kr/learn/courses/30/lessons/{problem_id}"


def build_mission(client, profile: dict, day: dt.date, sql_problems: list[dict] | None = None,
                  interview_questions: list[dict] | None = None, study: dict | None = None) -> list[dict]:
    """오늘 미션. 개수·습관은 개인 설정(core/settings.py)과 스터디 종류의 최소 기준을 따른다.
    interview_questions 는 이미 개인 개수에 맞춰 뽑은 목록이어야 한다 (트랙별 개수가 0이면 빠진다)."""
    from core import certs
    from core.recommend import pick_sqls
    from core.settings import HABITS, effective
    eff = effective(profile, study)
    counts = eff["counts"]
    base_level = int(profile.get("baseLevel") or DEFAULT_LEVEL)
    # 깃허브(백준허브)를 연결했으면 커밋으로, 아니면 solved.ac '맞은 문제'로 확인한다
    algo_verifier = "github_commit" if profile.get("githubRepo") else "solvedac"
    picked = pick_algorithm(client, profile.get("solvedHandle") or profile["bojHandle"], base_level, counts["algo"]) \
        if counts["algo"] and profile.get("bojHandle") else []
    items = [{"type": "algorithm", "source": "boj", "id": p["id"], "title": p["title"], "level": p["level"],
              "label": p["label"], "verifier": algo_verifier, "status": "todo"} for p in picked]

    # SQL(프로그래머스)은 공개 API가 없어 깃허브 커밋으로만 확인할 수 있다 -> 깃허브 연결한 사람만
    if counts["sql"] and profile.get("githubRepo"):
        for sql in pick_sqls(sql_problems if sql_problems is not None else load_sql_problems(), day, counts["sql"]):
            items.append({"type": "sql", "source": "programmers", "id": sql["id"], "title": sql["title"],
                          "level": sql.get("level"), "label": "SQL", "verifier": "github_commit", "status": "todo"})

    for q in interview_questions or []:  # 인성 · CS 기본 · CS 심화 · 직무 면접
        if not counts.get(q["track"], 0):
            continue
        source = {"cs_advanced": "notion", "job": "ai"}.get(q["track"], "bank")
        items.append({"type": "interview", "source": source, **q, "label": q["track"], "verifier": "ai_grade",
                      "status": "todo"})

    items += certs.mission_items(profile.get("certs") or [], day)  # 시험 14일 전부터 자격증 공부

    for h in eff["habits"]:  # 기본 습관 (자정 판정에 포함)
        title = f"{HABITS[h]['label']}" + (f" ({eff['wakeTime']}까지)" if h == "wake" else "")
        verifier = {"apply": "mail_or_proof",
                    "scrap": "notion_or_proof" if profile.get("notionScrapDbId") else "proof_ai"}.get(h, "proof_ai")
        items.append({"type": "habit", "kind": h, "id": f"habit-{h}", "title": title,
                      "verifier": verifier, "status": "todo"})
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
                 now: dt.datetime | None = None, streak: int = 0, notes: list[str] | None = None,
                 job: str | None = None) -> dict:
    """채널과 무관한 '미션 카드' 데이터. 디스코드·슬랙·앱이 각자 모양으로 그린다."""
    now = now or dt.datetime.now(KST)
    done = sum(1 for it in items if it.get("status") == "done")
    rows, answers, seen = [], [], {}
    for i, it in enumerate(items):
        if it["type"] == "interview":  # 질문마다 [답변하기] 버튼 (custom_id 에 주인·날짜·위치)
            from core.interview import TRACKS
            t = TRACKS.get(it.get("track"), {"emoji": "🎤", "label": "면접"})
            seen[it.get("track")] = seen.get(it.get("track"), 0) + 1
            n = seen[it.get("track")]
            name = ("🔁 " if it.get("retry") else f"{t['emoji']} ") + t["label"] + (f" {n}" if n > 1 else "")
            answers.append({"custom_id": f"iv:{discord_id}:{day.strftime('%Y%m%d')}:{i}",
                            "label": ("✅ " if it.get("status") == "done" else "") + name + ("" if it.get("status") == "done" else " 답변하기"),
                            "done": it.get("status") == "done"})
        if it["type"] == "algorithm":
            rows.append({"text": it["title"], "meta": level_to_korean(it["level"]),
                         "url": boj_url(it["id"]), "done": it.get("status") == "done"})
        elif it["type"] == "interview":
            from core.interview import TRACKS
            t = TRACKS.get(it.get("track"), {"emoji": "🎤", "label": "면접"})
            is_done = it.get("status") == "done"  # 'done'(완료 개수)을 덮어쓰지 않게 다른 이름을 쓴다
            meta = f"{t['emoji']} {t['label']}" + (f" · {it['score']}점" if is_done and it.get("score") is not None
                                                  else "")
            if it.get("retry"):
                meta = "🔁 다시 · " + meta
            rows.append({"text": it["title"], "meta": meta, "url": None, "done": is_done})
        elif it["type"] in ("habit", "scrap"):
            from core.settings import HABITS
            h = HABITS.get(it.get("kind") or "scrap")
            how = {"mail_or_proof": " · 메일 자동", "notion_or_proof": " · 노션 스크랩 자동"}.get(it.get("verifier"), "")
            rows.append({"text": it["title"], "meta": f"{h['emoji']} 습관{how}", "url": None,
                         "done": it.get("status") == "done"})
        elif it["type"] == "cert":
            rows.append({"text": it["title"], "meta": f"📜 D-{it.get('dday', '?')}", "url": None,
                         "done": it.get("status") == "done"})
        elif it["type"] == "apply":
            from core.applications import item_meta
            rows.append({"text": it["title"], "meta": item_meta(it, day), "url": it.get("url"),
                         "done": it.get("status") == "done"})
        elif it["type"] == "sql":
            rows.append({"text": it["title"], "meta": f"SQL Lv{it['level']}" if it.get("level") else "SQL",
                         "url": programmers_url(it["id"]), "done": it.get("status") == "done"})
        else:
            continue
        # 공통(습관·자격증·지원)과 직무(문제·면접)로 나누고, 그 줄에서 바로 누를 버튼을 붙인다
        row = rows[-1]
        row["group"] = "common" if it["type"] in COMMON_TYPES else "job"
        kind = {"habit": it.get("kind"), "scrap": "scrap", "cert": "cert"}.get(it["type"])
        if row["done"]:
            row["button"] = None
        elif it["type"] == "interview":
            row["button"] = {"custom_id": answers[-1]["custom_id"], "label": "답변"}
        else:
            row["button"] = {"custom_id": f"pf:{discord_id}:{day.strftime('%Y%m%d')}:{kind}", "label": "인증"} if kind else None
    from core.jobs import JOBS
    groups = []
    for gid, title in (("common", "🌱 공통 미션"),
                       ("job", "💼 직무 미션" + (f" · {JOBS[job]['label']}" if job in JOBS else ""))):
        picked = [r for r in rows if r["group"] == gid]
        if picked:
            groups.append({"id": gid, "title": title, "rows": picked,
                           "done": sum(r["done"] for r in picked), "total": len(picked)})
    return {
        "mention": discord_id,
        "title": f"📅 {day.month}/{day.day} ({WEEKDAYS[day.weekday()]}) 오늘의 미션",
        "progress_bar": progress_bar(done, len(items)),
        "done": done,
        "total": len(items),
        "time_left": time_left_text(now),
        "rows": rows,
        "groups": groups,
        "answers": answers,
        # CS 질문이 있으면 답하기 전에 읽을 자료 버튼 (core/study.py)
        "study": f"st:{discord_id}:{day.strftime('%Y%m%d')}"
                 if any(it["type"] == "interview" and it.get("track") in ("cs_basic", "cs_advanced") for it in items) else None,
        "empty": None if items else "오늘은 추천할 문제를 찾지 못했어요. `/등록`으로 백준 아이디와 기준 티어를 확인해 주세요.",
        "streak": streak,
        "notes": list(notes or []),  # 미션은 아니지만 알려 줄 것 (예: 면접 진행 중인 회사)
        "footer": "문제는 풀면 자동 체크 · 버튼 대신 `/인증`, `/면접답변`도 돼요 · 개수 바꾸기는 `/설정`"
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
