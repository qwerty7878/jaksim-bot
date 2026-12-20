"""자격증 디데이. 채널과 무관.

사용자가 /자격증으로 이름·시험일(·접수 시작일)을 넣는다. 시험일은 해마다 바뀌므로
공식 일정을 정확히 아는 사용자가 직접 넣는 방식을 기본으로 한다 (목록은 이름 자동완성용).
- 아침 브리핑: 60일 안의 시험 디데이, 접수 시작 전날 알림
- 미션: 시험 14일 전부터 '자격증 공부' 항목 (/인증 종류:자격증 사진으로 AI 확인)
"""

import datetime as dt

MISSION_FROM_DAYS = 14
BRIEF_WITHIN_DAYS = 60
MAX_CERTS = 5
PRESETS = ["정보처리기사", "정보보안기사", "리눅스마스터 1급", "리눅스마스터 2급", "네트워크관리사 2급", "SQLD", "SQLP",
           "ADsP", "빅데이터분석기사", "AWS SAA", "CKA", "토익", "토익스피킹", "오픽", "한국사능력검정시험"]


def parse_date(text: str | None) -> dt.date | None:
    try:
        return dt.date.fromisoformat((text or "").strip().replace(".", "-").replace("/", "-"))
    except ValueError:
        return None


def upsert(certs: list[dict], name: str, exam: dt.date, reg: dt.date | None) -> list[dict]:
    rest = [c for c in certs or [] if c["name"] != name]
    item = {"name": name[:40], "examDate": exam.isoformat()}
    if reg:
        item["regDate"] = reg.isoformat()
    return sorted(rest + [item], key=lambda c: c["examDate"])[:MAX_CERTS]


def dday_text(n: int) -> str:
    return "D-day" if n == 0 else f"D-{n}"


def notes(certs: list[dict], day: dt.date) -> list[str]:
    parts = []
    for c in certs or []:
        exam = parse_date(c.get("examDate"))
        if exam and 0 <= (exam - day).days <= BRIEF_WITHIN_DAYS:
            n = (exam - day).days
            parts.append(("⚠️ " if n <= 1 else "") + f"{c['name']} {dday_text(n)}")
        reg = parse_date(c.get("regDate"))
        if reg and (reg - day).days in (0, 1):
            parts.append(f"🗓️ {c['name']} 접수 {'오늘' if reg == day else '내일'} 시작")
    return ["📜 " + " · ".join(parts)] if parts else []


def mission_items(certs: list[dict], day: dt.date) -> list[dict]:
    out = []
    for c in certs or []:
        exam = parse_date(c.get("examDate"))
        if exam and 1 <= (exam - day).days <= MISSION_FROM_DAYS:
            out.append({"type": "cert", "id": f"cert-{c['name']}", "title": f"{c['name']} 공부",
                        "dday": (exam - day).days, "verifier": "proof_ai", "status": "todo"})
    return out[:2]


def list_text(certs: list[dict], day: dt.date) -> str:
    if not certs:
        return ("등록한 자격증이 없어요. `/자격증 이름:정보보안기사 시험일:2027-03-14` 처럼 추가하세요.\n"
                "-# 접수 시작일(`접수시작:`)도 넣으면 전날 알려 드려요. 시험 14일 전부터 공부 미션이 생겨요.")
    lines = ["📜 **내 자격증**"]
    for c in certs:
        exam = parse_date(c["examDate"])
        n = (exam - day).days if exam else None
        when = dday_text(n) if n is not None and n >= 0 else "지남"
        lines.append(f"- {c['name']} · {c['examDate']} ({when})" + (f" · 접수 {c['regDate']}" if c.get("regDate") else ""))
    lines.append("-# 지우려면 `/자격증 이름:<이름> 삭제:True`")
    return "\n".join(lines)
