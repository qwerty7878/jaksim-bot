"""오늘의 문제 고르기.

알고리즘 3문제: 기준 티어(level L)를 중심으로
  쉬움 L-3 ~ L-2, 적당 L-1 ~ L, 도전 L+1 ~ L+2
  - 이미 푼 문제 제외 (-@solved.ac핸들)
  - 300명 이상 푼 문제 우선 (검증된 문제 위주)
  - 앱 권한 검색은 100자·8항 제한이 있어 조건을 짧게 유지한다
SQL 1문제: data/sql.json 목록을 날짜 순서로 돌아가며 출제
"""

import datetime as dt
import json
import os

from core.tiers import clamp, level_to_str

# 기준 레벨(현재 티어)에서 몇 단계 아래/위를 뽑을지. 예: 골드3(13) 기준
#   쉬움 = 실버3~실버1, 적당 = 골드5~골드4, 도전 = 골드3~골드2
SLOTS = [
    ("쉬움", -5, -3),
    ("적당", -2, -1),
    ("도전", 0, 1),
]
MIN_SOLVED = 300
# 백준 문제만 고르는 검색 조건. scripts/check_solvedac.py 결과를 보고 채운다 (예: "judge:boj").
JUDGE_FILTER = os.environ.get("SOLVEDAC_JUDGE_FILTER", "")


def build_query(handle: str, low: int, high: int, min_solved: int | None = MIN_SOLVED) -> str:
    parts = [f"*{level_to_str(low)}..{level_to_str(high)}", f"-@{handle}"]
    if min_solved:
        parts.append(f"s#{min_solved}..")
    if JUDGE_FILTER:
        parts.append(JUDGE_FILTER)
    return " ".join(parts)


def pick_algorithm(client, handle: str, base_level: int, count: int = 3) -> list[dict]:
    """count개: 쉬움 -> 적당 -> 도전 순서를 반복한다 (5개면 쉬움·적당·도전·쉬움·적당)"""
    picked: list[dict] = []
    picked_ids: set[int] = set()

    for i in range(max(0, count)):
        label, lo, hi = SLOTS[i % len(SLOTS)]
        low, high = clamp(base_level + lo), clamp(base_level + hi)
        choice = None
        for query in (build_query(handle, low, high), build_query(handle, low, high, None)):
            for _ in range(2):  # 같은 문제가 겹치면 한 번 더 뽑는다
                p = client.random_problem(query)
                if p is None:
                    break
                if p["id"] not in picked_ids:
                    choice = p
                    break
            if choice:
                break
        if choice:
            picked_ids.add(choice["id"])
            picked.append({**choice, "label": label})
    return picked


def load_sql_problems(path: str | None = None) -> list[dict]:
    path = path or os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "sql.json")
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f).get("problems", [])
    except FileNotFoundError:
        return []


SQL_START = dt.date(2026, 12, 20)  # 이 날 목록의 첫 문제(Lv1)부터 하루 하나씩


def pick_sqls(problems: list[dict], day: dt.date, n: int, start: dt.date = SQL_START) -> list[dict]:
    """하루 n문제씩 순서대로 (n이 바뀌어도 겹치지 않게 날짜 x n 위치부터)"""
    if not problems or n <= 0:
        return []
    base = (day - start).days * n
    return [problems[(base + k) % len(problems)] for k in range(min(n, len(problems)))]


def pick_sql(problems: list[dict], day: dt.date, start: dt.date = SQL_START) -> dict | None:
    """시작일부터 하루에 하나씩 순서대로. 끝까지 가면 처음부터 다시"""
    if not problems:
        return None
    return problems[(day - start).days % len(problems)]
