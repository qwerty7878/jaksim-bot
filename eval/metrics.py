"""평가 지표. 입력은 채점 기록(답변마다 여러 번 채점한 결과), 외부 의존성 없음.

calls: [{"row": "d001", "run": 0, "score": 78 | None, "passed": bool | None, "seconds": 3.2, "error": None | "timeout"}]
"""

import math
import statistics


def _pct(sorted_vals: list[float], p: float) -> float:
    """최근접 순위 방식 백분위 (p: 0~100)"""
    k = max(0, math.ceil(p / 100 * len(sorted_vals)) - 1)
    return sorted_vals[k]


def summarize(calls: list[dict], human: dict) -> dict:
    """human: {row id: human_pass(True/False/None)}

    - pass_agreement: 채점 한 번 한 번을 사람 판정과 비교한 일치율 (운영에서는 한 번만 채점하므로 주 지표)
    - pass_agreement_majority: 답변별 다수결 판정과 사람 판정의 일치율 (참고)
    - score_std_mean / max: 같은 답변을 여러 번 채점한 점수의 표준편차(모집단) 평균·최댓값
    - pass_flip_rows: 반복 채점에서 합격·불합격이 갈린 답변 수
    - seconds_*: 성공한 호출의 응답 시간
    """
    by_row = {}
    for c in calls:
        by_row.setdefault(c["row"], []).append(c)

    ok = [c for c in calls if c.get("score") is not None]
    agree = [c["passed"] == human[c["row"]] for c in ok if human.get(c["row"]) is not None]
    false_pass = sum(1 for c in ok if human.get(c["row"]) is False and c["passed"])
    false_fail = sum(1 for c in ok if human.get(c["row"]) is True and not c["passed"])

    majority, stds, ranges, flips = [], [], [], 0
    for rid, cs in by_row.items():
        good = [c for c in cs if c.get("score") is not None]
        if not good:
            continue
        passes = [c["passed"] for c in good]
        if len(set(passes)) > 1:
            flips += 1
        if human.get(rid) is not None:
            majority.append((sum(passes) * 2 > len(passes)) == human[rid])
        if len(good) >= 2:
            scores = [c["score"] for c in good]
            stds.append(statistics.pstdev(scores))
            ranges.append(max(scores) - min(scores))

    secs = sorted(c["seconds"] for c in ok)
    errors = {}
    for c in calls:
        if c.get("score") is None:
            errors[c.get("error") or "unknown"] = errors.get(c.get("error") or "unknown", 0) + 1

    r = lambda v, n=3: round(v, n) if v is not None else None  # noqa: E731
    return {
        "rows": len(by_row),
        "calls": len(calls),
        "failed_calls": len(calls) - len(ok),
        "errors": errors,
        "labeled_calls": len(agree),
        "pass_agreement": r(sum(agree) / len(agree)) if agree else None,
        "pass_agreement_majority": r(sum(majority) / len(majority)) if majority else None,
        "false_pass_calls": false_pass,  # 사람은 불합격인데 AI가 합격
        "false_fail_calls": false_fail,  # 사람은 합격인데 AI가 불합격
        "score_std_mean": r(statistics.fmean(stds), 2) if stds else None,
        "score_std_max": r(max(stds), 2) if stds else None,
        "score_range_mean": r(statistics.fmean(ranges), 2) if ranges else None,
        "pass_flip_rows": flips,
        "seconds_mean": r(statistics.fmean(secs), 2) if secs else None,
        "seconds_p50": r(_pct(secs, 50), 2) if secs else None,
        "seconds_p95": r(_pct(secs, 95), 2) if secs else None,
    }
