"""자격증 공식 일정 (운영자가 해마다 갱신). 채널과 무관.

날짜 출처 — 새해 일정이 공고되면 여기만 고치면 된다. 접수 전에는 공식 사이트 최종 확인을 안내한다.
  - 기사·산업기사 2027: 한국산업인력공단 2027년도 국가기술자격검정 시행공고 (큐넷 공지 ARTL_SEQ 5283125)
    정리 사이트 2곳(bluesharehub 2026-12-11, invione 정보처리기사)이 같은 날짜임을 확인 (2026-12-21)
  - 한국사능력검정 2027: 국사편찬위원회 2027년도 시행 일정 (2026-10-30 발표, 11-03 공지)
    정리 사이트 2곳(foxcg, invione 82회)이 같은 날짜임을 확인. 합격자 발표일은 회차별 응시요강에서 재확인 필요
이벤트 kind: reg(접수 기간) · exam(시험, 기사 필기는 CBT 기간이라 본인 날짜를 따로 넣을 수 있다) · result(발표)
"""

import datetime as dt

YEAR = 2027
CHECK_URL = {"qnet": "https://www.q-net.or.kr", "history": "https://www.historyexam.go.kr"}


def _d(md: str) -> str:
    m, d = md.split(".")
    return f"{YEAR}-{int(m):02d}-{int(d):02d}"


def _ev(kind, label, start, end=None):
    e = {"kind": kind, "label": label, "start": _d(start)}
    if end:
        e["end"] = _d(end)
    return e


# 기사·산업기사 정기 (회차: 필기 접수, 필기 시험, 필기 발표, 실기 접수, 실기 시험, 최종 발표 1차)
_GISA = {
    1: [("1.18", "1.21"), ("2.12", "3.2"), "3.10", ("3.22", "3.25"), ("4.17", "5.4"), "6.4"],
    2: [("4.12", "4.15"), ("5.7", "5.26"), "6.2", ("6.15", "6.18"), ("7.10", "7.28"), "9.3"],
    3: [("7.20", "7.23"), ("8.13", "9.1"), "9.8", ("9.21", "9.24"), ("10.30", "11.19"), "12.24"],
}


def _gisa_events(r: int, practical_only: bool) -> list[dict]:
    wr, we, wres, pr, pe, final = _GISA[r]
    written = [_ev("reg", "필기 접수", *wr), _ev("exam", "필기 시험", *we), _ev("result", "필기 발표", wres)]
    practical = [_ev("reg", "실기 접수", *pr), _ev("exam", "실기 시험", *pe), _ev("result", "최종 발표", final)]
    return practical if practical_only else written + practical


# 한국사능력검정 (회차: 정기 접수, 시험일, 합격자 발표, 시행 급수)
_HISTORY = {
    82: [("1.12", "1.19"), "2.13", "2.26", "심화"],
    83: [("4.20", "4.27"), "5.23", "6.4", "심화·기본"],
    84: [("7.6", "7.13"), "8.7", "8.20", "심화·기본"],
    85: [("9.6", "9.13"), "10.16", "10.29", "심화"],
    86: [("11.2", "11.9"), "11.27", "12.10", "심화"],
}


def _history_events(r: int) -> list[dict]:
    reg, exam, result, _ = _HISTORY[r]
    return [_ev("reg", "접수", *reg), _ev("exam", "시험", exam), _ev("result", "발표", result)]


PRESETS = {
    # 값: (표시 이름, 회차 목록, 일정 만드는 함수, 확인 사이트)
    "정보처리기사": ("정보처리기사", list(_GISA), lambda r, p: _gisa_events(r, p), "qnet"),
    "정보처리산업기사": ("정보처리산업기사", list(_GISA), lambda r, p: _gisa_events(r, p), "qnet"),
    "한능검 심화": ("한국사능력검정 심화", list(_HISTORY), lambda r, p: _history_events(r), "history"),
    "한능검 기본": ("한국사능력검정 기본", [r for r, v in _HISTORY.items() if "기본" in v[3]],
                 lambda r, p: _history_events(r), "history"),
}


def round_label(preset: str, r: int) -> str:
    return f"{r}회" if preset.startswith("한능검") else f"{YEAR} {r}회"


def schedule(preset: str, round_no: int | None, day: dt.date, practical_only: bool = False) -> dict | None:
    """프리셋 일정. 회차를 안 주면 접수가 아직 안 끝난 가장 가까운 회차.
    반환: {"name", "round", "events", "site"} 또는 None (그 회차가 없거나 올해 회차가 다 지남)"""
    if preset not in PRESETS:
        return None
    name, rounds, make, site = PRESETS[preset]
    if round_no is None:
        for r in rounds:
            first_reg = make(r, practical_only)[0]
            if dt.date.fromisoformat(first_reg.get("end") or first_reg["start"]) >= day:
                round_no = r
                break
        else:
            return None
    if round_no not in rounds:
        return None
    label = round_label(preset, round_no) + (" 실기" if practical_only and not preset.startswith("한능검") else "")
    return {"name": f"{name} {label}", "round": round_no, "events": make(round_no, practical_only),
            "site": CHECK_URL[site]}
