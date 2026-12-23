"""백준허브 커밋으로 푼 문제를 알아내는 로직 (깃허브 웹훅 push 이벤트).

백준허브 커밋 경로 예:
  백준/Silver/1182. 부분수열의 합/부분수열의 합.py     (공백은 U+2005 특수 공백)
  프로그래머스/lv2/59034. 모든 레코드 조회하기/...
첫 폴더로 사이트를, 세 번째 폴더 앞 숫자로 문제 번호를 읽는다.
"""

import hashlib
import hmac
import re

SITES = {"백준": "boj", "프로그래머스": "programmers"}
_ID = re.compile(r"^(\d+)\.")


def normalize_repo(text: str) -> str | None:
    """'https://github.com/A/B(.git)' 또는 'A/B' -> 'a/b' (대소문자 무시)"""
    t = text.strip().rstrip("/")
    t = re.sub(r"^(https?://)?(www\.)?github\.com/", "", t, flags=re.I)
    t = re.sub(r"\.git$", "", t)
    parts = t.split("/")
    if len(parts) != 2 or not all(re.fullmatch(r"[A-Za-z0-9_.-]+", p) for p in parts):
        return None
    return t.lower()


def verify_signature(secret: str, body: bytes, header: str | None) -> bool:
    """X-Hub-Signature-256 검증"""
    if not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header[len("sha256="):])


def solved_from_paths(paths: list[str]) -> set[tuple[str, int]]:
    """커밋 파일 경로들 -> {("boj", 1182), ("programmers", 59034)}"""
    found = set()
    for path in paths:
        parts = path.split("/")
        if len(parts) < 3 or parts[0] not in SITES:
            continue
        m = _ID.match(parts[2])
        if m:
            found.add((SITES[parts[0]], int(m.group(1))))
    return found


def paths_from_push(payload: dict) -> list[str]:
    paths = []
    for commit in payload.get("commits", []):
        paths += commit.get("added", []) + commit.get("modified", [])
    return paths


def problem_key(it: dict) -> tuple[str, int] | None:
    """미션 항목 -> ("boj", 1182). 문제가 아닌 항목(습관 'habit-wake', 면접·자격증 등)은 None"""
    if it.get("source") not in SITES.values():
        return None
    try:
        return it["source"], int(it["id"])
    except (KeyError, TypeError, ValueError):
        return None


def matches(items: list[dict], solved: set[tuple[str, int]]) -> bool:
    """이번 커밋에 오늘 미션 문제가 하나라도 있었는지 (이미 체크된 것 포함)"""
    return any(problem_key(it) in solved for it in items)


def mark_done(items: list[dict], solved: set[tuple[str, int]], when: str) -> int:
    """오늘 미션 중 푼 문제를 done 으로 바꾸고, 새로 완료된 개수를 돌려준다"""
    newly = 0
    for it in items:
        if it.get("status") != "done" and problem_key(it) in solved:
            it["status"] = "done"
            it["doneAt"] = when
            newly += 1
    return newly
