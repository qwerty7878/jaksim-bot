"""'해설 보기' 예시를 운영과 같은 코드(core/explain.py, review.ask_ai)로 만든다. 유료 호출.

    set -a; . ./.env; set +a
    python3 -m eval.rag.examples --yes --max-calls 20

- 고르는 순서는 실행 전에 정해져 있다: keys.json 순서로 엄격 정답이 있는 핵심 앞 8개 + 정답이 없는 핵심 앞 2개.
- 재시도·대체 AI를 포함해 HTTP 요청 하나하나를 세고 상한에서 멈춘다. 결과를 보고 다시 뽑지 않는다.
- --redo explained|unexplained: 프롬프트를 고쳤을 때, 해설이 나온(안 나온) 핵심을 전부 다시 부른다(일부만 고르지 않음).
  이미 쓴 호출 수에 이어서 세므로 --max-calls 는 처음부터의 누적 상한이다. 이전 결과는 previous 에 남긴다.
- --extra: 정답이 없는 나머지 핵심도 불러 근거 없이 해설을 만드는지 확인한다.
저장소(DB)는 쓰지 않는다. 결과: eval/rag_data/explain_examples.json (git 제외)
"""
import argparse
import json
import os
import sys

from core import explain, review
from eval.rag.judge import Budget

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("RAG_DATA_DIR") or os.path.join(os.path.dirname(HERE), "rag_data")
WITH_ANSWER, WITHOUT_ANSWER = 8, 2


def choose(strict: dict, order: list) -> tuple[list, list]:
    have, none = [k for k in order if strict[k]], [k for k in order if not strict[k]]
    return have[:WITH_ANSWER] + none[:WITHOUT_ANSWER], none[WITHOUT_ANSWER:]


def count_requests(budget: Budget):
    """review 의 HTTP 요청을 모두 세고, 상한을 넘으면 요청을 보내지 않는다"""
    def wrap(fn):
        def call(*a, **kw):
            if not budget.take():
                raise review.ReviewError("budget_exhausted", f"{budget.limit}회")
            return fn(*a, **kw)
        return call
    review._openai_post, review._post = wrap(review._openai_post), wrap(review._post)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--yes", action="store_true")
    ap.add_argument("--extra", action="store_true")
    ap.add_argument("--redo", choices=("explained", "unexplained"))
    ap.add_argument("--max-calls", type=int, default=20)
    args = ap.parse_args(argv)

    def load(name):
        with open(os.path.join(DATA, name), encoding="utf-8") as f:
            return json.load(f)
    index, strict = load("explain_index.json"), load("gold_ai.json")["before_review"]["strict"]
    main_ids, extra_ids = choose(strict, [k["id"] for k in load("candidates.json")["keys"]])
    ids, kept, used = main_ids + (extra_ids if args.extra else []), {}, 0
    if args.redo:
        prev = load("explain_examples.json")
        kept, used = {x["id"]: x for x in prev["items"]}, prev["calls_used"]
        ids = [k for k, x in kept.items() if x["ok"] == (args.redo == "explained")]
    print(f"부를 핵심 {ids} · 이미 쓴 호출 {used}회 · 누적 상한 {args.max_calls}회")
    if not args.yes:
        print("실제 호출은 --yes 를 붙여 실행하세요.")
        return 1
    budget, out = Budget(args.max_calls), dict(kept)
    budget.used = used
    count_requests(budget)
    for kid in ids:
        qid, k = map(int, kid.split(":"))
        before = budget.used
        try:
            r = explain.explain(index["entries"][str(qid)], qid, k, review.ask_ai)
        except review.ReviewError as e:
            r = {"ok": False, "reason": f"ai_error:{e.code}"}
        out[kid] = {"id": kid, "example": kid in main_ids, "strict_answer": bool(strict[kid]),
                    "requests": budget.used - before, **r}
        if kid in kept:
            out[kid]["previous"] = kept[kid]
        print(kid, "정답 있음" if strict[kid] else "정답 없음", "→", "해설" if r["ok"] else r["reason"],
              f"(누적 {budget.used}회)")
        with open(os.path.join(DATA, "explain_examples.json"), "w", encoding="utf-8") as f:
            json.dump({"calls_used": budget.used, "max_calls": args.max_calls, "items": list(out.values())}, f,
                      ensure_ascii=False, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
