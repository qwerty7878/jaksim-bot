"""주간 현황표: 서버(허브) 사람들의 월~일 미션 결과와 합계. 채널과 무관.

done(전부 완료) · part(일부) · none(하나도 안 함) · off(미션 없던 날) · wait(아직 판정 전)
"""
import datetime as dt

KINDS = (("백준", lambda it: it["type"] == "algorithm"), ("SQL", lambda it: it["type"] == "sql"),
         ("면접", lambda it: it["type"] == "interview"),
         ("지원", lambda it: it["type"] == "apply" or it.get("kind") == "apply"),
         ("습관", lambda it: it["type"] in ("habit", "scrap", "cert") and it.get("kind") != "apply"))


def week_start(day: dt.date) -> dt.date:
    return day - dt.timedelta(days=day.weekday())


def day_mark(mission: dict | None, day: dt.date, judged: dt.date) -> str:
    if day > judged:
        return "wait"
    items = (mission or {}).get("items") or []
    done = sum(1 for it in items if it.get("status") == "done")
    return "off" if not items else "done" if done == len(items) else "part" if done else "none"


def board_view(repo, profiles: list[dict], judged: dt.date) -> dict:
    """judged(마지막으로 판정한 날)가 들어 있는 주의 표. 이번 주에 미션이 하루도 없던 사람은 뺀다"""
    start, rows = week_start(judged), []
    for p in profiles:
        marks, items = [], []
        for d in (start + dt.timedelta(days=i) for i in range(7)):
            mission = repo.get_mission(p["userId"], d) if d <= judged else None
            marks.append(day_mark(mission, d, judged))
            items += (mission or {}).get("items") or []
        if not items:
            continue
        done = [it for it in items if it.get("status") == "done"]
        rows.append({"discordId": p["discordId"], "marks": marks, "days": marks.count("done"),
                     "done": len(done), "total": len(items),
                     "kinds": [(label, sum(1 for it in done if match(it))) for label, match in KINDS]})
    rows.sort(key=lambda r: (-r["days"], -r["done"]))
    return {"start": start, "end": start + dt.timedelta(days=6), "judged": judged, "rows": rows}
