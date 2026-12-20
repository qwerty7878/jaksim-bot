"""자격증 디데이. 채널과 무관.

두 가지로 등록한다.
  - 종목 고르기 (/자격증 종목:정보처리기사 회차:1): core.certdata 의 공식 일정으로 접수·시험·발표를 모두 채운다
  - 직접 넣기 (/자격증 이름:… 시험일:… 접수시작:… 발표일:…): 목록에 없는 시험
저장 모양: {"name", "events": [{"kind": reg|exam|result, "label", "start", "end"?}], "site"?}
  예전 모양 {"name", "examDate", "regDate"?} 도 읽을 수 있다.
아침 브리핑 (📜 한 줄)
  - 자격증마다 '다음 일정'의 디데이 (60일 안)
  - 접수 시작 전날·당일, 접수 마지막 날(오후 6시 마감 주의), 시험 당일, 발표 당일은 따로 강조
미션: 시험 14일 전부터 '○○ 공부' (/인증 종류:자격증)
"""

import datetime as dt

MISSION_FROM_DAYS = 14
BRIEF_WITHIN_DAYS = 60
MAX_CERTS = 5


def parse_date(text: str | None) -> dt.date | None:
    try:
        return dt.date.fromisoformat((text or "").strip().replace(".", "-").replace("/", "-"))
    except ValueError:
        return None


def dday_text(n: int) -> str:
    return "D-day" if n == 0 else f"D-{n}"


def events_of(cert: dict) -> list[dict]:
    if cert.get("events"):
        return cert["events"]
    out = []  # 예전 모양
    if cert.get("regDate"):
        out.append({"kind": "reg", "label": "접수", "start": cert["regDate"]})
    if cert.get("examDate"):
        out.append({"kind": "exam", "label": "시험", "start": cert["examDate"]})
    return out


def _span(e: dict) -> tuple[dt.date, dt.date]:
    s = dt.date.fromisoformat(e["start"])
    return s, dt.date.fromisoformat(e["end"]) if e.get("end") else s


def last_day(cert: dict) -> dt.date | None:
    ev = events_of(cert)
    return max(_span(e)[1] for e in ev) if ev else None


def custom(name: str, exam: dt.date, reg: dt.date | None = None, result: dt.date | None = None) -> dict:
    ev = []
    if reg:
        ev.append({"kind": "reg", "label": "접수", "start": reg.isoformat()})
    ev.append({"kind": "exam", "label": "시험", "start": exam.isoformat()})
    if result:
        ev.append({"kind": "result", "label": "발표", "start": result.isoformat()})
    return {"name": name[:40], "events": ev}


def set_my_exam_date(cert: dict, exam: dt.date) -> bool:
    """기사 필기처럼 시험 '기간'인 경우, 그 기간 안의 내 시험일로 디데이를 맞춘다"""
    for e in cert["events"]:
        if e["kind"] == "exam":
            s, t = _span(e)
            if s <= exam <= t:
                e["mine"] = exam.isoformat()
                return True
    return False


def upsert(certs: list[dict], cert: dict) -> list[dict]:
    rest = [c for c in certs or [] if c["name"] != cert["name"]]
    return sorted(rest + [cert], key=lambda c: events_of(c)[0]["start"] if events_of(c) else "")[:MAX_CERTS]


def _exam_day(e: dict) -> dt.date:
    return dt.date.fromisoformat(e["mine"]) if e.get("mine") else _span(e)[0]


def _alerts(cert: dict, day: dt.date) -> list[str]:
    name, out = cert["name"], []
    for e in events_of(cert):
        s, t = _span(e)
        if e["kind"] == "reg":
            if s == day + dt.timedelta(days=1):
                out.append(f"🗓️ {name} {e['label']} 내일 시작")
            elif s == day:
                out.append(f"🗓️ {name} {e['label']} 오늘 시작")
            if t == day and s != t:
                out.append(f"⏰ {name} {e['label']} 오늘 마감")
        elif e["kind"] == "exam" and _exam_day(e) == day:
            out.append(f"⚠️ {name} {e['label']} 오늘")
        elif e["kind"] == "result" and s == day:
            out.append(f"🎉 {name} {e['label']} 오늘")
    return out


def next_event(cert: dict, day: dt.date) -> tuple[dict, int] | None:
    """아직 안 끝난 첫 일정과 그 디데이 (진행 중이면 0)"""
    for e in events_of(cert):
        s, t = _span(e)
        start = _exam_day(e) if e["kind"] == "exam" else s
        end = start if e["kind"] == "exam" and e.get("mine") else t
        if end >= day:
            return e, max(0, (start - day).days)
    return None


def notes(certs: list[dict], day: dt.date) -> list[str]:
    parts = []
    for c in certs or []:
        alerts = _alerts(c, day)
        if alerts:
            parts += alerts
            continue
        nxt = next_event(c, day)
        if nxt and nxt[1] <= BRIEF_WITHIN_DAYS:
            e, n = nxt
            parts.append(f"{c['name']} {e['label']} " + ("진행 중" if n == 0 else dday_text(n)))
    return ["📜 " + " · ".join(parts)] if parts else []


def mission_items(certs: list[dict], day: dt.date) -> list[dict]:
    out = []
    for c in certs or []:
        for e in events_of(c):
            if e["kind"] != "exam":
                continue
            n = (_exam_day(e) - day).days
            if 1 <= n <= MISSION_FROM_DAYS:
                out.append({"type": "cert", "id": f"cert-{c['name']}", "title": f"{c['name']} {e['label']} 공부",
                            "dday": n, "verifier": "proof_ai", "status": "todo"})
                break
    return out[:2]


def _fmt(e: dict) -> str:
    s, t = _span(e)
    text = f"{s.month}.{s.day}" + (f"~{t.month}.{t.day}" if t != s else "")
    return text + (f" (내 날짜 {dt.date.fromisoformat(e['mine']).month}.{dt.date.fromisoformat(e['mine']).day})"
                   if e.get("mine") else "")


def list_text(certs: list[dict], day: dt.date) -> str:
    if not certs:
        return ("등록한 자격증이 없어요.\n"
                "- 목록에 있는 시험: `/자격증 종목:정보처리기사` (회차를 비우면 가장 가까운 회차)\n"
                "- 직접 넣기: `/자격증 이름:정보보안기사 시험일:2027-03-14 접수시작:2027-02-01`\n"
                "-# 접수 시작·마감, 시험, 발표 날을 아침 브리핑에서 알려 드리고, 시험 14일 전부터 공부 미션이 생겨요.")
    lines = ["📜 **내 자격증**"]
    for c in certs:
        lines.append(f"**{c['name']}**")
        nxt = next_event(c, day)
        for e in events_of(c):
            mark = " ◀ " + ("진행 중" if nxt[1] == 0 else dday_text(nxt[1])) if nxt and nxt[0] is e else ""
            done = "~~" if _span(e)[1] < day else ""
            lines.append(f"- {done}{e['label']} {_fmt(e)}{done}{mark}")
        if c.get("site"):
            lines.append(f"-# 접수 전 공식 일정 확인: <{c['site']}>")
    lines.append("-# 지우려면 `/자격증 이름:<이름> 삭제:True` · 기사 필기는 `/자격증 이름:<이름> 시험일:<내 날짜>`로 디데이를 맞춰요")
    return "\n".join(lines)
