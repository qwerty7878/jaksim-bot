"""해설 검색 실험의 정답 표시 (터미널).

    python3 -m eval.rag.label

핵심마다 후보 구역을 번호로 보여 준다. 맞는 번호를 여러 개 고르거나 0(맞는 것 없음).
b=이전, v번호=본문 전체 보기, q=그만하고 저장 여부 묻기.
후보 순서는 섞여 있고 검색 방식·순위는 보여 주지 않는다. 끝나면 선택 개수를 보여 주고 저장할지 묻는다.
결과: eval/rag_data/gold.json (git 제외)
"""
import json
import os
import re
import sys
import textwrap
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(os.path.dirname(HERE), "rag_data")
EXCERPT = 300


def parse_choice(text: str, n: int):
    """입력 한 줄을 해석한다. 반환: (종류, 값)."""
    t = text.strip().lower()
    if t == "b":
        return "back", None
    if t == "q":
        return "quit", None
    if t == "0":
        return "none", []
    m = re.fullmatch(r"v\s*(\d+)", t)
    if m:
        i = int(m.group(1))
        return ("view", i - 1) if 1 <= i <= n else ("error", f"1~{n} 사이 번호를 써 주세요.")
    parts = [p for p in re.split(r"[\s,]+", t) if p]
    if not parts or not all(p.isdigit() for p in parts):
        return "error", "번호(여러 개는 띄어쓰기나 쉼표), 0, b, v번호, q 중 하나를 입력해 주세요."
    nums = sorted({int(p) for p in parts})
    if 0 in nums:
        return "error", "0(맞는 것 없음)은 다른 번호와 함께 쓸 수 없어요."
    bad = [x for x in nums if x > n]
    if bad:
        return "error", f"없는 번호예요: {', '.join(map(str, bad))} (1~{n})"
    return "pick", [x - 1 for x in nums]


def summarize(answers: dict, total: int) -> dict:
    done = {k: v for k, v in answers.items() if v is not None}
    return {"total": total, "labeled": len(done),
            "with_match": sum(1 for v in done.values() if v),
            "no_match": sum(1 for v in done.values() if not v),
            "selected": sum(len(v) for v in done.values())}


def _excerpt(text: str) -> str:
    one = " ".join(text.split())
    return one if len(one) <= EXCERPT else one[:EXCERPT] + f" …(+{len(one) - EXCERPT}자)"


def _show(i, total, item, picked):
    print("\n" + "=" * 72)
    print(f"[{i + 1}/{total}] 질문: {item['question']}")
    print(f"        핵심: {item['key']}")
    print("이 핵심을 해설하는 근거가 되는 구역을 모두 고르세요.")
    print("-" * 72)
    for j, c in enumerate(item["candidates"], 1):
        print(f"{j:>2}) {c['title']}  [{c['source']}]")
        for line in textwrap.wrap(_excerpt(c["text"]), 66):
            print("      " + line)
    if picked is not None:
        cur = "0(맞는 것 없음)" if not picked else " ".join(str(x + 1) for x in picked)
        print(f"(지금 선택: {cur})")


def run(items, picks, inp=input, out=print):
    """핵심마다 후보 번호를 고르게 한다. picks: {핵심 id: [후보 위치]} (0이면 빈 목록). 그만하면 False."""
    i = 0
    while i < len(items):
        item = items[i]
        _show(i, len(items), item, picks.get(item["id"]))
        while True:
            kind, val = parse_choice(inp("번호 (여러 개 가능, 0=맞는 것 없음, b=이전, v번호=전체 보기, q=그만): "),
                                     len(item["candidates"]))
            if kind == "error":
                out("  " + val)
            elif kind == "view":
                c = item["candidates"][val]
                out(f"\n--- {val + 1}) {c['title']} ---\n{c['text']}\n---")
            else:
                break
        if kind == "quit":
            return False
        if kind == "back":
            if i == 0:
                out("  첫 번째 핵심이에요.")
            i = max(0, i - 1)
            continue
        picks[item["id"]] = val
        i += 1
    return True


def to_gold(items, picks) -> dict:
    return {it["id"]: [it["candidates"][j]["section"] for j in picks[it["id"]]]
            for it in items if it["id"] in picks}


def main(inp=input):
    with open(os.path.join(DATA, "candidates.json"), encoding="utf-8") as f:
        items = json.load(f)["keys"]
    gold_path = os.path.join(DATA, "gold.json")
    picks = {}
    if os.path.exists(gold_path):
        with open(gold_path, encoding="utf-8") as f:
            saved = json.load(f).get("gold", {})
        for it in items:
            if it["id"] in saved:
                picks[it["id"]] = [j for j, c in enumerate(it["candidates"]) if c["section"] in saved[it["id"]]]
        print(f"저장된 표시 {len(picks)}개를 불러왔어요. 다시 고르면 바뀝니다.")
    try:
        run(items, picks, inp=inp)
    except (KeyboardInterrupt, EOFError):
        print("\n중단했어요.")
    gold = to_gold(items, picks)
    s = summarize(gold, len(items))
    print("\n" + "=" * 72)
    print(f"표시한 핵심 {s['labeled']}/{s['total']}개 · 맞는 구역이 있는 핵심 {s['with_match']}개 · "
          f"맞는 것 없음 {s['no_match']}개 · 고른 구역 합계 {s['selected']}개")
    while True:
        try:
            ans = inp("저장할까요? 1=저장하지 않음, 2=저장: ").strip()
        except (KeyboardInterrupt, EOFError):
            ans = "1"
        if ans in ("1", "2"):
            break
        print("  1 또는 2를 입력해 주세요.")
    if ans != "2":
        print("저장하지 않았어요.")
        return 0
    with open(gold_path, "w", encoding="utf-8") as f:
        json.dump({"saved_at": datetime.now().isoformat(timespec="seconds"), "gold": gold},
                  f, ensure_ascii=False, indent=1)
    print(f"저장했어요: {os.path.relpath(gold_path)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
