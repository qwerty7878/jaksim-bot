"""오늘의 문제 고르기.

알고리즘 3문제: 기준 티어(level L)를 중심으로
  쉬움 L-6 ~ L-3, 적당 L-4 ~ L-2, 도전 L-2 ~ L
  - 이미 푼 문제 제외 (-@solved.ac핸들)
  - 코딩테스트에 자주 나오는 테마(THEMES)에서, 많은 사람이 푼 문제부터 (3000명 -> 1000명 -> 300명)
  - 앱 권한 검색은 100자·8항 제한이 있어 조건을 짧게 유지한다
SQL 1문제: data/sql.json 목록에서 Lv3 -> Lv4 -> Lv5 -> Lv2 순서로 하루 하나씩 (Lv1은 내지 않음)
"""

import datetime as dt
import json
import os
import random

from core.tiers import clamp, level_to_str

# 기준 레벨(현재 티어)에서 몇 단계 아래/위를 뽑을지. 예: 골드3(13) 기준
#   쉬움 = 실버4~실버1, 적당 = 실버2~골드5, 도전 = 골드5~골드3
SLOTS = [
    ("쉬움", -6, -3),
    ("적당", -4, -2),
    ("도전", -2, 0),
]
# 푼 사람 수 기준. 많이 푼 문제부터 찾고, 없을 때만 낮춘다
POPULAR, FAIRLY_POPULAR, MIN_SOLVED = 3000, 1000, 300
# 코딩테스트에 자주 나오는 테마 (solved.ac 태그)
THEMES = ["implementation", "simulation", "string", "dfs", "bfs", "data_structures", "stack", "queue",
          "priority_queue", "hash_set", "greedy", "bruteforcing", "backtracking", "dp", "binary_search",
          "two_pointer", "prefix_sum", "sorting"]
# 백준 문제만 고르는 검색 조건. scripts/check_solvedac.py 결과를 보고 채운다 (예: "judge:boj").
JUDGE_FILTER = os.environ.get("SOLVEDAC_JUDGE_FILTER", "")


def build_query(handle: str, low: int, high: int, min_solved: int | None = MIN_SOLVED,
                theme: str | None = None) -> str:
    parts = [f"*{level_to_str(low)}..{level_to_str(high)}", f"-@{handle}"]
    if min_solved:
        parts.append(f"s#{min_solved}..")
    if theme:
        parts.append(f"#{theme}")
    if JUDGE_FILTER:
        parts.append(JUDGE_FILTER)
    return " ".join(parts)


def _try_random(client, query: str) -> dict | None:
    from core.solvedac import SolvedAcError
    try:
        return client.random_problem(query)
    except SolvedAcError as e:
        if e.code == "http_400":  # 검색어를 거절해도 다음 조건으로 넘어간다 (미션이 통째로 빠지지 않게)
            return None
        raise


def pick_algorithm(client, handle: str, base_level: int, count: int = 3, rng=random) -> list[dict]:
    """count개: 쉬움 -> 적당 -> 도전 순서를 반복한다 (5개면 쉬움·적당·도전·쉬움·적당).
    문제마다 다른 테마로 많이 푼 문제부터 찾고, 없으면 푼 사람 수 -> 테마 순으로 조건을 푼다"""
    picked: list[dict] = []
    picked_ids: set[int] = set()
    themes = rng.sample(THEMES, len(THEMES))

    for i in range(max(0, count)):
        label, lo, hi = SLOTS[i % len(SLOTS)]
        low, high = clamp(base_level + lo), clamp(base_level + hi)
        mine = [themes[(2 * i + k) % len(themes)] for k in range(2)]
        tries = [(t, n) for n in (POPULAR, FAIRLY_POPULAR) for t in mine]
        tries += [(None, FAIRLY_POPULAR), (None, MIN_SOLVED)]
        choice = None
        for theme, solved in tries:
            query = build_query(handle, low, high, solved, theme)
            for _ in range(2):  # 같은 문제가 겹치면 한 번 더 뽑는다
                p = _try_random(client, query)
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


SQL_LEVELS = (3, 4, 5, 2)  # 출제 순서


def load_sql_problems(path: str | None = None) -> list[dict]:
    """출제 순서로 정렬한 목록. 레벨을 적지 않은 문제는 맨 앞에 둔다"""
    path = path or os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "sql.json")
    try:
        with open(path, encoding="utf-8") as f:
            problems = json.load(f).get("problems", [])
    except FileNotFoundError:
        return []
    order = {None: -1, **{lv: i for i, lv in enumerate(SQL_LEVELS)}}
    return sorted((p for p in problems if p.get("level") in order), key=lambda p: order[p.get("level")])


SQL_START = dt.date(2026, 12, 27)  # 이 날 목록의 첫 문제(Lv3)부터 하루 하나씩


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
