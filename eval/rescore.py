"""저장된 측정 결과(eval/results/*.json)와 지금의 사람 채점으로 지표를 다시 계산한다. AI를 부르지 않는다.

    python -m eval.rescore --latest dev               # dev 최근 결과
    python -m eval.rescore eval/results/20261224-...-dev.json
    python -m eval.rescore --latest dev --save-baseline   # split 전체를 잰 결과 + 사람 판정이 다 있을 때만

출력은 전체 지표뿐이다 (답변별 AI 점수는 보여 주지 않는다).
측정 뒤 답변 원문이 바뀐 줄은 계산에서 빼고 알려 준다.
"""

import argparse
import glob
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from eval import dataset as ds  # noqa: E402
from eval import run  # noqa: E402
from eval.metrics import summarize  # noqa: E402


def latest(split: str, results_dir: str | None = None) -> str:
    files = sorted(glob.glob(os.path.join(results_dir or run.RESULTS_DIR, f"*-{split}.json")))
    if not files:
        raise ds.DatasetError(f"{split} 측정 결과가 없음. 먼저 python -m eval.run --split {split} --yes")
    return files[-1]


def rescore(result: dict, rows: list[dict]) -> tuple[dict, dict, list[str]]:
    """(지표, 사람 판정, 답변이 바뀌어 뺀 id)"""
    by_id = {r["id"]: r for r in rows}
    saved_rows = result.get("rows") or {}
    changed = sorted(rid for rid, meta in saved_rows.items()
                     if rid not in by_id or run.answer_sha(by_id[rid]["answer"]) != meta.get("answer_sha"))
    calls = [c for c in result["calls"] if c["row"] not in changed]
    human = {c["row"]: by_id[c["row"]]["human_pass"] for c in calls}
    return summarize(calls, human), human, changed


def main(argv=None, log=print) -> dict:
    p = argparse.ArgumentParser(description="저장된 결과로 지표 다시 계산 (AI 호출 없음)")
    p.add_argument("path", nargs="?")
    p.add_argument("--latest", choices=ds.SPLITS, help="그 split의 가장 최근 결과")
    p.add_argument("--data", default=ds.DEFAULT_PATH)
    p.add_argument("--save-baseline", action="store_true")
    p.add_argument("--overwrite", action="store_true")
    a = p.parse_args(argv)
    if not a.path and not a.latest:
        p.error("결과 파일 경로나 --latest dev|test 가 필요")
    path = a.path or latest(a.latest)
    with open(path, encoding="utf-8") as f:
        result = json.load(f)
    rows = ds.load(a.data)
    ds.validate(rows)
    metrics, human, changed = rescore(result, rows)
    labeled = sum(v is not None for v in human.values())
    log(f"결과 파일: {path}")
    log(f"측정한 답변 {len(human)}개 중 사람 합격 판정 있음 {labeled}개" + (f", 답변이 바뀌어 뺌 {changed}" if changed else ""))
    log(json.dumps(metrics, ensure_ascii=False, indent=1))

    if a.save_baseline:
        split = result["split"]
        whole = {r["id"] for r in rows if r["split"] == split}
        if result.get("limit") or set(human) != whole:
            p.error("split 전체를 잰 결과만 기준값으로 저장한다 (--limit 결과이거나 답변 목록이 다름)")
        if labeled != len(human):
            p.error("사람 합격 판정이 빈 답변이 있어 기준값을 저장할 수 없음")
        out = os.path.join(run.BASELINE_DIR, f"{split}.json")
        if os.path.exists(out) and not a.overwrite:
            p.error(f"{out} 가 이미 있음. 덮어쓰려면 --overwrite")
        summary = {k: result[k] for k in ("grader", "split", "repeats", "commit", "created", "environment")
                   if k in result}
        run.write_baseline(out, {**summary, "metrics": metrics, "rescored_from": os.path.basename(path)},
                           [c for c in result["calls"] if c["row"] in human], human)
        log(f"기준값 저장: {out}")
    return metrics


if __name__ == "__main__":
    main()
