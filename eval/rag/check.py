"""AI 교차 판정(judge.json) 중 사람이 확인할 것만 y/n으로 확인하고 정답(gold.json)을 만든다.

    python3 -m eval.rag.check

확인 대상: 두 AI의 선택이 다른 핵심 전부(한쪽이 실패한 핵심 포함) + 일치한 핵심 중 무작위 5개.
화면에는 핵심, 후보 제목, 인용 문장만 짧게 보이고 어느 AI가 골랐는지는 숨긴다.
한 항목마다 자동 저장(check.progress.json)하고 다시 실행하면 이어서 한다.
전부 확인하면 "저장할까요? y=저장, n=계속 수정" → y일 때 gold.json 과 check_summary.json 을 쓴다.
정답은 AI가 만들고 사람이 일부만 확인한 것이다.
"""
import json
import os
import random
import sys
import textwrap
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("RAG_DATA_DIR") or os.path.join(os.path.dirname(HERE), "rag_data")
PROVIDERS = ("openai", "gemini")
SAMPLE_AGREED = 5
SEED = 20261224
QUOTE_CHARS = 220


def _short(text: str, n: int = QUOTE_CHARS) -> str:
    t = " ".join(text.split())
    return t if len(t) <= n else t[:n] + "…"


def build_items(judge: dict, items: list, seed: int = SEED) -> tuple[list, dict]:
    """확인 항목 목록과 핵심별 분류를 만든다. 순서는 seed로 고정."""
    by_id = {it["id"]: it for it in items}
    res = judge["results"]
    disagree, agreed = [], []
    for it in items:
        r = res[it["id"]]
        ok = all(r[p]["ok"] for p in PROVIDERS)
        if ok and set(r["openai"]["valid"]) == set(r["gemini"]["valid"]):
            agreed.append(it["id"])
        else:
            disagree.append(it["id"])
    rng = random.Random(seed)
    sample = sorted(rng.sample(agreed, min(SAMPLE_AGREED, len(agreed))))
    review_keys = [k for k in (disagree + sample)]
    rng.shuffle(review_keys)  # 불일치·표본이 섞여 보이게
    out = []
    for kid in review_keys:
        it, r = by_id[kid], res[kid]
        chosen = {}
        for p in PROVIDERS:
            for sid, q in r[p]["valid"].items():
                chosen.setdefault(sid, []).append(q)
        title = {c["section"]: c["title"] for c in it["candidates"]}
        if not chosen:
            out.append({"key_id": kid, "type": "none", "question": it["question"], "key": it["key"],
                        "titles": [c["title"] for c in it["candidates"]]})
        for sid in sorted(chosen, key=lambda s: [c["section"] for c in it["candidates"]].index(s)):
            quotes = list(dict.fromkeys(chosen[sid]))
            rng.shuffle(quotes)
            out.append({"key_id": kid, "type": "section", "section": sid, "question": it["question"],
                        "key": it["key"], "title": title[sid], "quotes": quotes})
    groups = {"disagree": disagree, "agreed": agreed, "agreed_sample": sample}
    return out, groups


def _show(i, total, item, cur):
    print("\n" + "=" * 72)
    print(f"[{i + 1}/{total}] 질문: {item['question']}")
    print(f"        핵심: {item['key']}")
    print("-" * 72)
    if item["type"] == "none":
        print("판정: 아래 후보 중 이 핵심을 실제로 설명하는 구역이 없다.")
        for t in item["titles"]:
            print("   · " + _short(t, 90))
        q = "이 판정이 맞나요? (y=맞음, n=틀림, b=이전, q=그만): "
    else:
        print(f"후보: {item['title']}")
        for qt in item["quotes"]:
            for j, line in enumerate(textwrap.wrap("“" + _short(qt) + "”", 66)):
                print(("   인용: " if j == 0 else "         ") + line)
        q = "이 구역이 핵심을 실제로 설명하나요? (y/n, b=이전, q=그만): "
    if cur is not None:
        print(f"(지금 답: {cur})")
    return q


def run(items, answers, start=0, inp=input, out=print, on_answer=None):
    i = start
    while i < len(items):
        it = items[i]
        key = f"{it['key_id']}|{it.get('section', 'none')}"
        prompt = _show(i, len(items), it, answers.get(key))
        while True:
            a = inp(prompt).strip().lower()
            if a == "" and key in answers:
                a = answers[key]
            if a in ("y", "n", "b", "q"):
                break
            out("  y, n, b, q 중 하나를 입력해 주세요.")
        if a == "q":
            return False
        if a == "b":
            if i == 0:
                out("  첫 번째 항목이에요.")
            i = max(0, i - 1)
            continue
        answers[key] = a
        if on_answer:
            on_answer(answers)
        i += 1
    return True


def make_gold(judge: dict, items: list, answers: dict, groups: dict) -> tuple[dict, list]:
    """확인하지 않은 일치 핵심은 AI 선택 그대로, 확인한 핵심은 사람이 y라고 한 구역만.
    '맞는 구역 없음' 판정에 사람이 n이라고 하면 정답을 정할 수 없어 측정에서 뺀다(disputed)."""
    res = judge["results"]
    reviewed = set(groups["disagree"]) | set(groups["agreed_sample"])
    gold, disputed = {}, []
    for it in items:
        kid = it["id"]
        if kid not in reviewed:
            gold[kid] = sorted(res[kid]["openai"]["valid"])
            continue
        if answers.get(f"{kid}|none") == "n":
            disputed.append(kid)
            continue
        gold[kid] = sorted(k.split("|", 1)[1] for k, v in answers.items()
                           if k.startswith(kid + "|") and v == "y" and not k.endswith("|none"))
    return gold, disputed


def summarize(items_rev: list, answers: dict, groups: dict) -> dict:
    def count(keys, kind=None):
        sel = [it for it in items_rev if it["key_id"] in keys and (kind is None or it["type"] == kind)]
        ys = sum(answers.get(f"{it['key_id']}|{it.get('section', 'none')}") == "y" for it in sel)
        return {"items": len(sel), "yes": ys, "no": len(sel) - ys}
    return {"review_items": len(items_rev), "answered": len(answers),
            "disagree_keys": len(groups["disagree"]), "agreed_keys": len(groups["agreed"]),
            "agreed_sample_keys": len(groups["agreed_sample"]),
            "disagree_items": count(set(groups["disagree"])),
            "agreed_sample_items": count(set(groups["agreed_sample"]))}


def main(inp=input):
    with open(os.path.join(DATA, "candidates.json"), encoding="utf-8") as f:
        items = json.load(f)["keys"]
    with open(os.path.join(DATA, "judge.json"), encoding="utf-8") as f:
        judge = json.load(f)
    rev, groups = build_items(judge, items)
    prog_path = os.path.join(DATA, "check.progress.json")
    answers = {}
    if os.path.exists(prog_path):
        with open(prog_path, encoding="utf-8") as f:
            saved = json.load(f)
        if saved.get("judge_created_at") == judge["created_at"]:
            answers = saved["answers"]
    valid_keys = {f"{it['key_id']}|{it.get('section', 'none')}" for it in rev}
    answers = {k: v for k, v in answers.items() if k in valid_keys}
    total = len(rev)

    def save_progress(a):
        _write_json(prog_path, {"judge_created_at": judge["created_at"],
                                "updated_at": datetime.now().isoformat(timespec="seconds"), "answers": a})

    print(f"{total}개 중 {len(answers)}개 완료")
    keyof = lambda it: f"{it['key_id']}|{it.get('section', 'none')}"  # noqa: E731
    start = next((i for i, it in enumerate(rev) if keyof(it) not in answers), total)
    while True:
        if len(answers) < total or start < total:
            try:
                done = run(rev, answers, start=min(start, max(0, total - 1)), inp=inp, on_answer=save_progress)
            except (KeyboardInterrupt, EOFError):
                done = False
            if not done or len(answers) < total:
                print(f"\n진행 상황은 저장돼 있어요. {total}개 중 {len(answers)}개 완료. 다시 실행하면 이어서 해요.")
                return 0
        s = summarize(rev, answers, groups)
        print("\n" + "=" * 72)
        print(f"{total}개 중 {len(answers)}개 완료 · y {sum(v == 'y' for v in answers.values())}개 · "
              f"n {sum(v == 'n' for v in answers.values())}개")
        try:
            a = inp("저장할까요? y=저장, n=계속 수정: ").strip().lower()
            while a not in ("y", "n"):
                a = inp("  y 또는 n을 입력해 주세요: ").strip().lower()
            if a == "n":
                raw = inp(f"몇 번째 항목부터 고칠까요? (1~{total}, Enter=1): ").strip()
                start = int(raw) - 1 if raw.isdigit() and 1 <= int(raw) <= total else 0
                print("답은 그대로예요. 바꾸지 않을 항목은 Enter로 넘기세요.")
                continue
        except (KeyboardInterrupt, EOFError):
            print(f"\n진행 상황은 저장돼 있어요. {total}개 중 {len(answers)}개 완료. 최종 저장은 하지 않았어요.")
            return 0
        gold, disputed = make_gold(judge, items, answers, groups)
        now = datetime.now().isoformat(timespec="seconds")
        _write_json(os.path.join(DATA, "gold.json"), {
            "saved_at": now, "method": "AI 교차 판정(GPT·Gemini) + 사람 일부 확인",
            "judge_created_at": judge["created_at"], "gold": gold, "disputed": disputed})
        _write_json(os.path.join(DATA, "check_summary.json"), {
            "saved_at": now, "agreement": judge["agreement"], "calls_used": judge["calls_used"],
            "models": judge["models"], "human": s, "disputed": disputed, "groups": groups})
        print("저장했어요: eval/rag_data/gold.json, eval/rag_data/check_summary.json")
        return 0


def _write_json(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


if __name__ == "__main__":
    sys.exit(main())
