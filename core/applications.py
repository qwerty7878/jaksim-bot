"""노션 '지원 현황' DB 연동. 채널과 무관.

DB 속성(사용자 노션 기준): 이름(회사, 제목) · 상태(서류/코테/인적성/면접/합격, status) · 마감일(date)
                          · 제출 여부(checkbox) · 직무명(text) · 기업 규모(select) · URL(url)
속성 이름은 PROPS 에서 바꿀 수 있다 (다른 사람의 노션 양식에 맞출 때).

미션에 들어가는 것
  - 마감 MISSION_DAYS일 안(D-1, D-day)인데 제출 안 한 곳 -> "○○ 지원서 제출" (노션에서 제출 체크하면 완료)
    그보다 앞(D-3, D-2)은 미션이 아니라 브리핑에 '마감 임박'으로만 보여 준다 (미리 실패 처리되지 않게)
  - 하루 목표(선택): 오늘 만든 지원 페이지 중 제출 체크된 것이 목표 수 이상이면 완료
노션은 변경을 알려 주지 않으므로 /지원 · 밤 리마인드 · 자정 판정 때 다시 읽어 완료를 맞춘다.
"""

import datetime as dt

KST = dt.timezone(dt.timedelta(hours=9))
DEADLINE_DAYS = 3  # 브리핑에 '마감 임박'으로 보여 줄 범위
MISSION_DAYS = 1   # 이 안으로 들어오면 미션 (D-1, D-day)
STAGES = ["서류", "코테", "인적성", "면접", "합격"]  # 앞 단계 -> 뒤 단계
STAGE_EMOJI = {"서류": "📄", "코테": "💻", "인적성": "🧠", "면접": "🎤", "합격": "🎉"}
PROPS = {"company": "이름", "stage": "상태", "deadline": "마감일", "submitted": "제출 여부",
         "role": "직무명", "size": "기업 규모", "applied": "지원일"}
# '지원일'은 메일로 기록할 때 봇이 DB에 추가한다. 백필로 2주 전 지원을 오늘 기록해도 오늘 1일1지원으로 세지 않기 위해


def _date(value: str | None) -> dt.date | None:
    if not value:
        return None
    try:
        if "T" in value:
            return dt.datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(KST).date()
        return dt.date.fromisoformat(value[:10])
    except ValueError:
        return None


def parse_page(page: dict) -> dict:
    from core.notion import prop_value
    # '제출 여부' 열을 지운 표는 지원한 곳만 적는 표로 본다 (없는 열을 '미제출'로 읽지 않게)
    has_submitted = PROPS["submitted"] in (page.get("properties") or {})
    return {
        "pageId": page.get("id"),
        "url": page.get("url"),
        "company": (prop_value(page, PROPS["company"]) or "").strip() or "(이름 없음)",
        "stage": prop_value(page, PROPS["stage"]) or "서류",
        "deadline": _date(prop_value(page, PROPS["deadline"])),
        "submitted": bool(prop_value(page, PROPS["submitted"])) if has_submitted else True,
        "role": (prop_value(page, PROPS["role"]) or "").strip(),
        "size": prop_value(page, PROPS["size"]),
        "created": _date(page.get("created_time")),
        "applied": _date(prop_value(page, PROPS["applied"])),
    }


def load_applications(notion, database_id: str) -> list[dict]:
    return [parse_page(p) for p in notion.query_all(database_id) if not p.get("archived") and not p.get("in_trash")]


def d_day(deadline: dt.date, day: dt.date) -> str:
    n = (deadline - day).days
    return "D-day" if n == 0 else (f"D-{n}" if n > 0 else f"D+{-n}")


# ── 미션 항목 ──
def deadline_items(apps: list[dict], day: dt.date, within: int = MISSION_DAYS) -> list[dict]:
    soon = [a for a in apps if not a["submitted"] and a["deadline"] and 0 <= (a["deadline"] - day).days <= within]
    soon.sort(key=lambda a: a["deadline"])
    # 미션 메시지는 스터디 채널에 올라가므로 회사 이름은 넣지 않는다 (링크는 본인 노션에서만 열림)
    return [{"type": "apply", "kind": "deadline", "source": "notion", "id": a["pageId"], "url": a["url"],
             "title": "지원서 제출", "company": a["company"], "deadline": a["deadline"].isoformat(),
             "verifier": "notion_submitted", "status": "todo"} for a in soon]


def daily_goal_item(goal: int) -> list[dict]:
    if not goal or goal <= 0:
        return []
    return [{"type": "apply", "kind": "daily", "source": "notion", "id": f"daily-{goal}", "url": None,
             "title": f"오늘 {goal}곳 지원하기", "goal": goal, "verifier": "notion_created", "status": "todo"}]


def applied_day(a: dict) -> dt.date | None:
    """지원한 날: 노션 '지원일' > 메일로 확인한 날(봇 DB) > 페이지를 만든 날.
    메일로 만든 행인데 지원 날짜를 모르면(불합격 메일 등) None 이라 어느 날에도 세지 않는다"""
    if a.get("applied"):
        return a["applied"]
    return a["mailDay"] if "mailDay" in a else a.get("created")


def merge_mail_days(apps: list[dict], days: dict) -> list[dict]:
    """봇 DB에 저장한 지원 날짜({페이지 ID: 날짜 또는 None})를 붙인다"""
    for a in apps:
        if a["pageId"] in days:
            a["mailDay"] = days[a["pageId"]]
    return apps


def submitted_today(apps: list[dict], day: dt.date) -> int:
    return sum(1 for a in apps if a["submitted"] and applied_day(a) == day)


def item_meta(item: dict, day: dt.date) -> str:
    if item.get("kind") == "deadline":
        return f"📮 지원 · {d_day(dt.date.fromisoformat(item['deadline']), day)}"
    if item.get("kind") == "daily":
        return f"📮 지원 · {item.get('progress', 0)}/{item.get('goal', 1)}곳"
    return "📮 지원"


def refresh_items(items: list[dict], apps: list[dict], day: dt.date, now_iso: str) -> int:
    """노션 상태로 지원 항목 완료를 맞춘다. 새로 완료된 개수 반환 (완료를 되돌리지는 않는다)"""
    by_id = {a["pageId"]: a for a in apps}
    newly = 0
    for it in items:
        if it.get("status") == "done":
            continue
        if it.get("type") == "habit" and it.get("kind") == "apply":  # 1일1지원 습관: 오늘 제출한 지원이 노션에 있으면
            if submitted_today(apps, day) >= 1:
                it.update(status="done", doneAt=now_iso)
                newly += 1
            continue
        if it.get("type") != "apply":
            continue
        if it.get("kind") == "deadline":
            done = bool((by_id.get(it["id"]) or {}).get("submitted"))
        elif it.get("kind") == "daily":
            it["progress"] = submitted_today(apps, day)
            done = it["progress"] >= int(it.get("goal") or 1)
        else:
            continue
        if done:
            it.update(status="done", doneAt=now_iso)
            newly += 1
    return newly


def sync_today(repo, notion, profile: dict, day: dt.date, now_iso: str) -> dict:
    """노션을 다시 읽어 오늘 미션의 지원 항목과 브리핑을 맞춘다.
    반환: {"apps", "mission", "newly"}. 설정이 없거나 미션이 없으면 mission=None"""
    db = profile.get("notionApplyDbId")
    if not db or notion is None:
        return {"apps": [], "mission": None, "newly": 0}
    apps = merge_mail_days(load_applications(notion, db), repo.get_apply_days(profile["userId"]))
    mission = repo.get_mission(profile["userId"], day)
    if not mission:
        return {"apps": apps, "mission": None, "newly": 0}
    import copy
    from core.mission import save_item_changes
    before = copy.deepcopy(mission["items"])
    newly = refresh_items(mission["items"], apps, day, now_iso)
    # 자격증 디데이 줄(📜)은 노션과 상관없으니 그대로 두고 지원 브리핑만 새로 만든다
    notes = [n for n in (mission.get("notes") or []) if n.startswith("📜")] + briefing(apps, day)
    if save_item_changes(repo, profile["userId"], day, before, mission["items"]):
        mission = repo.get_mission(profile["userId"], day) or mission  # 다른 요청이 바꾼 항목까지 최신으로
    if notes != (mission.get("notes") or []):
        repo.set_mission_notes(profile["userId"], day, notes)
    mission["notes"] = notes
    return {"apps": apps, "mission": mission, "newly": newly}


def _props(company: str | None = None, role: str | None = None, stage: str | None = None,
           submitted: bool | None = None, applied: dt.date | None = None) -> dict:
    p = {}
    if applied is not None:
        p[PROPS["applied"]] = {"date": {"start": applied.isoformat()}}
    if company is not None:
        p[PROPS["company"]] = {"title": [{"text": {"content": company[:100]}}]}
    if role:
        p[PROPS["role"]] = {"rich_text": [{"text": {"content": role[:100]}}]}
    if stage is not None:
        p[PROPS["stage"]] = {"status": {"name": stage}}
    if submitted is not None:
        p[PROPS["submitted"]] = {"checkbox": submitted}
    return p


def apply_mail_event(notion, database_id: str, apps: list[dict], event: dict, mail_date: str,
                     with_applied: bool = False, columns: set | None = None, save_day=None) -> dict:
    """채용 메일 하나를 노션 지원 현황에 반영. 단계는 앞으로만 간다 (늦게 온 메일이 되돌리지 않게).
    columns: 노션 DB에 실제로 있는 열. 사용자가 지운 열에 쓰면 노션이 요청 전체를 거절하므로 빼고 쓴다 (None이면 모두 있음)
    save_day(페이지 ID, 날짜 또는 None): 메일로 확인한 지원 날짜를 봇 DB에 저장. 노션에 '지원일' 열이 없어도 지원한 날을 안다
    반환: {"action": created|advanced|noted|unchanged, "company", "stage"}"""
    from core.mailparse import KINDS, same_company
    from core.notion import NotionError
    has = lambda props: {k: v for k, v in props.items() if columns is None or k in columns}  # noqa: E731
    mail_day = _date(mail_date) if event["kind"] == "applied" else None  # 지원 완료 메일만 지원한 날을 알려 준다

    def remember(a: dict) -> None:
        if save_day:
            save_day(a["pageId"], mail_day)
        a["mailDay"] = mail_day

    app = next((a for a in apps if same_company(a["company"], event["company"])), None)
    stage = event["stage"]
    note = f"📧 {mail_date[:10]} {KINDS[event['kind']]} 메일 (작심삼백일 자동 기록)"

    if app is None:
        applied = mail_day if with_applied else None
        props = _props(event["company"], event["role"], stage if stage in STAGES else "서류", True, applied)
        page = notion.create_page(database_id, has(props))
        new = parse_page(page)
        apps.append(new)
        remember(new)  # 메모 쓰기가 실패해도 '오늘 추가한 행'으로 세지 않게 먼저 저장
        if stage not in STAGES:  # 불합격처럼 단계가 없는 메일로 처음 알게 된 경우
            notion.append_text(page["id"], note)
        return {"action": "created", "company": event["company"], "stage": stage}

    if mail_day and (applied_day(app) is None or mail_day > applied_day(app)):  # 늦게 온 지난 메일은 날짜를 되돌리지 않는다
        remember(app)
    rank = {s: i for i, s in enumerate(STAGES)}
    if stage in rank and rank[stage] > rank.get(app["stage"], 0):
        notion.update_page(app["pageId"], has(_props(stage=stage, submitted=True)))
        app.update(stage=stage, submitted=True)
        notion.append_text(app["pageId"], note)
        return {"action": "advanced", "company": app["company"], "stage": stage}
    if stage == "불합격":
        try:  # 노션 '상태'에 불합격 옵션이 있으면 바꾸고, 없으면 페이지에 기록만 남긴다
            notion.update_page(app["pageId"], _props(stage="불합격"))
            app["stage"] = "불합격"
        except NotionError as e:
            if e.code != "validation":
                raise
        notion.append_text(app["pageId"], note)
        return {"action": "noted", "company": app["company"], "stage": stage}
    if event["kind"] == "applied" and not app["submitted"]:
        notion.update_page(app["pageId"], _props(submitted=True))
        app["submitted"] = True
        return {"action": "advanced", "company": app["company"], "stage": app["stage"]}
    return {"action": "unchanged", "company": app["company"], "stage": app["stage"]}


# ── 브리핑 · /지원 ──
def briefing(apps: list[dict], day: dt.date) -> list[str]:
    """미션 아래에 붙는 한 줄. 스터디 채널에 보이므로 회사 이름 없이 개수만 (자세히는 /지원)"""
    parts = []
    soon = sorted([a for a in apps if not a["submitted"] and a["deadline"]
                   and MISSION_DAYS < (a["deadline"] - day).days <= DEADLINE_DAYS], key=lambda a: a["deadline"])
    if soon:
        parts.append(f"📮 마감 임박 {len(soon)}곳 ({d_day(soon[0]['deadline'], day)})")
    for stage in ("면접", "인적성", "코테"):
        n = sum(1 for a in apps if a["stage"] == stage and a["submitted"])
        if n:
            parts.append(f"{STAGE_EMOJI[stage]} {stage} {n}곳")
    missed = sum(1 for a in apps if not a["submitted"] and a["deadline"] and a["deadline"] < day
                 and (day - a["deadline"]).days <= 7)
    if missed:
        parts.append(f"⚠️ 마감 지난 미제출 {missed}곳")
    return [" · ".join(parts) + " · 자세히는 `/지원`"] if parts else []


def week_range(day: dt.date) -> tuple[dt.date, dt.date]:
    start = day - dt.timedelta(days=day.weekday())
    return start, start + dt.timedelta(days=6)


def stats(apps: list[dict], day: dt.date) -> dict:
    start, end = week_range(day)
    submitted = [a for a in apps if a["submitted"]]
    passed = [a for a in submitted if a["stage"] in STAGES[1:]]  # 서류 다음 단계로 간 곳
    return {
        "week": sum(1 for a in submitted if applied_day(a) and start <= applied_day(a) <= end),
        "total": len(submitted),
        "passed": len(passed),
        "pass_rate": round(len(passed) * 100 / len(submitted)) if submitted else None,
    }


def status_text(apps: list[dict], day: dt.date) -> str:
    """/지원 응답"""
    if not apps:
        return "지원 현황 DB가 비어 있어요. 노션에 지원한 회사를 추가해 보세요."
    lines = ["📮 **지원 현황**"]
    todo = sorted([a for a in apps if not a["submitted"] and a["deadline"] and a["deadline"] >= day],
                  key=lambda a: a["deadline"])
    if todo:
        lines.append("**제출 전**")
        lines += [f"- {a['company']}" + (f" ({a['role']})" if a["role"] else "") + f" · {d_day(a['deadline'], day)}"
                  for a in todo[:5]]
    for stage in reversed(STAGES[1:]):
        group = [a for a in apps if a["stage"] == stage and a["submitted"]]
        if group:
            lines.append(f"**{STAGE_EMOJI[stage]} {stage}** · " + ", ".join(a["company"] for a in group[:6])
                         + (f" 외 {len(group) - 6}곳" if len(group) > 6 else ""))
    s = stats(apps, day)
    rate = f" · 서류 통과율 {s['pass_rate']}% ({s['passed']}/{s['total']})" if s["pass_rate"] is not None else ""
    lines.append(f"-# 이번 주 지원 {s['week']}곳 · 전체 제출 {s['total']}곳{rate}")
    return "\n".join(lines)
