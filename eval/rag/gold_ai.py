"""AI 2종의 판정(judge.json)만으로 정답을 만들고 청크 설정 A·B의 상위 3개 적중률을 비교한다.

    python3 -m eval.rag.gold_ai

이 정답은 AI 2종의 판정으로 만든 정답이며 사람 검수는 하지 않음.
그 뒤 Claude가 원문을 핵심과 대조해 내용이 빠진 구역을 뺐다(gold_review.json, 이유 포함). 점검 전·후를 모두 계산한다.
- 엄격(strict): GPT와 Gemini가 둘 다 고른 구역만 정답
- 넓음(broad):  둘 중 하나라도 고른 구역이 정답
사람이 확인하다 멈춘 기록(check.progress.json)은 읽지 않는다. 비어 있는 값을 임의로 채우지 않는다:
한쪽 AI라도 판정에 실패한 핵심이 있으면 멈추고, 정답 구역이 없는 핵심은 적중률에서 빼고 따로 센다.
AI를 부르지 않는다. 결과: eval/rag_data/gold_ai.json, retrieval_score.json (git 제외)
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("RAG_DATA_DIR") or os.path.join(os.path.dirname(HERE), "rag_data")
PROVIDERS = ("openai", "gemini")
METHOD = "AI 2종의 판정으로 만든 정답이며 사람 검수는 하지 않음"
CRITERIA = ("strict", "broad")
REVIEW_NOTE = "원문 점검(Claude)으로 핵심의 내용이 빠진 구역을 뺌"


def make_gold(judge: dict) -> dict:
    """{"strict": {핵심: [구역]}, "broad": {...}}. 판정 실패가 있으면 ValueError"""
    out = {c: {} for c in CRITERIA}
    for kid, r in judge["results"].items():
        failed = [p for p in PROVIDERS if not (r.get(p) or {}).get("ok")]
        if failed:
            raise ValueError(f"{kid}: {', '.join(failed)} 판정이 없어 정답을 만들 수 없음")
        g, m = (set(r[p]["valid"]) for p in PROVIDERS)
        out["strict"][kid] = sorted(g & m)
        out["broad"][kid] = sorted(g | m)
    return out


def apply_review(gold: dict, review: dict) -> dict:
    """점검에서 뺀 구역만 제거한다. 점검하지 않은 정답 구역이 있으면 멈춘다 (빠뜨린 채 계산하지 않게)"""
    removed, kept = review["removed"], review["kept"]
    out = {}
    for c in CRITERIA:
        out[c] = {}
        for kid, sections in gold[c].items():
            unseen = set(sections) - set(removed.get(kid, {})) - set(kept.get(kid, []))
            if unseen:
                raise ValueError(f"{kid}: 점검하지 않은 구역 {sorted(unseen)}")
            out[c][kid] = [s for s in sections if s not in removed.get(kid, {})]
    return out


def score(gold: dict, retrieval: dict, config: str) -> dict:
    """상위 3개 청크 중 하나라도 정답 구역에 걸치면 적중. 정답이 없는 핵심은 분모에서 뺀다."""
    hits, misses, empty = [], [], []
    for kid, sections in gold.items():
        if not sections:
            empty.append(kid)
            continue
        got = {s for h in retrieval["keys"][kid][config][:retrieval["top_k"]] for s in h["sections"]}
        (hits if got & set(sections) else misses).append(kid)
    n = len(hits) + len(misses)
    return {"hits": len(hits), "total": n, "rate": round(len(hits) / n, 4) if n else None,
            "missed_ids": misses, "no_answer": len(empty), "no_answer_ids": empty}


def _load(name):
    with open(os.path.join(DATA, name), encoding="utf-8") as f:
        return json.load(f)


def _save(name, obj):
    with open(os.path.join(DATA, name), "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)


def main():
    judge, retrieval = _load("judge.json"), _load("retrieval.json")
    with open(os.path.join(HERE, "gold_review.json"), encoding="utf-8") as f:
        review = json.load(f)
    before = make_gold(judge)
    gold = apply_review(before, review)
    sort_only = {c: {k: [s for s in v if k != "12:1" or s not in review["removed"]["12:1"]]
                     for k, v in before[c].items()} for c in CRITERIA}
    scores = {}
    print(METHOD)
    for name, g in (("점검 전", before), ("정렬(12:1)만 뺌", sort_only), ("점검 후", gold)):
        scores[name] = {c: {cfg: score(g[c], retrieval, cfg) for cfg in retrieval["configs"]} for c in CRITERIA}
        print(f"[{name}]")
        for c in CRITERIA:
            for cfg, s in scores[name][c].items():
                print(f"  {c:6} {cfg}({retrieval['configs'][cfg]['size']}자) 적중 {s['hits']}/{s['total']} "
                      f"· 놓침 {s['missed_ids']} · 정답 없는 핵심 {s['no_answer']}개 {s['no_answer_ids']}")
    _save("gold_ai.json", {"method": f"{METHOD}. {REVIEW_NOTE}", "judge_created_at": judge["created_at"],
                           "models": judge["models"], **gold, "before_review": before})
    _save("retrieval_score.json", {"method": f"{METHOD}. {REVIEW_NOTE}", "scores": scores})
    return 0


if __name__ == "__main__":
    sys.exit(main())
