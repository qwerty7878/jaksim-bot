"""해설 검색 실험의 정답 표시 (터미널).

    python3 -m eval.rag.label

핵심마다 후보 구역을 번호로 보여 준다. 맞는 번호를 여러 개 고르거나 0(맞는 것 없음).
b=이전, v번호=본문 전체 보기, Enter=지금 선택 그대로, q=그만(진행 상황은 남음).
핵심 하나를 표시할 때마다 진행 파일에 자동 저장하고, 다시 실행하면 이어서 한다.
전부 표시하면 선택 개수를 보여 주고 "저장할까요? y=저장, n=계속 수정" 을 묻는다.
후보 순서는 섞여 있고 검색 방식·순위는 보여 주지 않는다.
결과: eval/rag_data/gold.json, 진행: eval/rag_data/gold.progress.json (모두 git 제외)
"""
import json
import os
import re
import sys
import textwrap
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("RAG_DATA_DIR") or os.path.join(os.path.dirname(HERE), "rag_data")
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


PROMPT = "번호 (여러 개 가능, 0=맞는 것 없음, b=이전, v번호=전체 보기, Enter=그대로, q=그만): "


def run(items, picks, start=0, inp=input, out=print, on_pick=None):
    """start번째 핵심부터 표시. picks: {핵심 id: [후보 위치]} (0이면 빈 목록).
    한 핵심을 정할 때마다 on_pick(picks) 를 부른다. 끝까지 가면 True, q면 False."""
    i = start
    while i < len(items):
        item = items[i]
        cur = picks.get(item["id"])
        _show(i, len(items), item, cur)
        while True:
            raw = inp(PROMPT)
            if not raw.strip() and cur is not None:
                kind, val = "keep", cur
                break
            kind, val = parse_choice(raw, len(item["candidates"]))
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
        if on_pick:
            on_pick(picks)
        i += 1
    return True


def to_gold(items, picks) -> dict:
    return {it["id"]: [it["candidates"][j]["section"] for j in picks[it["id"]]]
            for it in items if it["id"] in picks}


def from_gold(items, gold) -> dict:
    return {it["id"]: [j for j, c in enumerate(it["candidates"]) if c["section"] in gold[it["id"]]]
            for it in items if it["id"] in gold}


def _write_json(path, obj):
    """반쯤 쓴 파일이 남지 않게 임시 파일에 쓰고 바꿔 끼운다."""
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def _read_gold(path):
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f).get("gold", {})


def _first_open(items, picks):
    return next((i for i, it in enumerate(items) if it["id"] not in picks), len(items))


def main(inp=input):
    with open(os.path.join(DATA, "candidates.json"), encoding="utf-8") as f:
        items = json.load(f)["keys"]
    gold_path = os.path.join(DATA, "gold.json")
    prog_path = os.path.join(DATA, "gold.progress.json")
    saved = _read_gold(prog_path)
    if saved is None:
        saved = _read_gold(gold_path) or {}
    picks = from_gold(items, saved)
    total = len(items)

    def save_progress(p):
        _write_json(prog_path, {"updated_at": datetime.now().isoformat(timespec="seconds"),
                                "gold": to_gold(items, p)})

    print(f"{total}개 중 {len(picks)}개 완료")
    start = _first_open(items, picks)
    while True:
        if start < total or len(picks) < total:
            try:
                finished = run(items, picks, start=min(start, total - 1), inp=inp, on_pick=save_progress)
            except (KeyboardInterrupt, EOFError):
                finished = False
            if not finished or len(picks) < total:
                print(f"\n진행 상황은 저장돼 있어요. {total}개 중 {len(picks)}개 완료. 다시 실행하면 이어서 해요.")
                return 0
        s = summarize(to_gold(items, picks), total)
        print("\n" + "=" * 72)
        print(f"{total}개 중 {s['labeled']}개 완료 · 맞는 구역이 있는 핵심 {s['with_match']}개 · "
              f"맞는 것 없음(0) {s['no_match']}개 · 고른 구역 합계 {s['selected']}개")
        try:
            ans = inp("저장할까요? y=저장, n=계속 수정: ").strip().lower()
            while ans not in ("y", "n"):
                ans = inp("  y 또는 n을 입력해 주세요: ").strip().lower()
            if ans == "n":
                raw = inp(f"몇 번째 핵심부터 고칠까요? (1~{total}, Enter=1): ").strip()
                start = int(raw) - 1 if raw.isdigit() and 1 <= int(raw) <= total else 0
                print("표시한 내용은 그대로예요. 바꾸지 않을 핵심은 Enter로 넘기세요.")
                continue
        except (KeyboardInterrupt, EOFError):
            print(f"\n진행 상황은 저장돼 있어요. {total}개 중 {len(picks)}개 완료. 최종 저장은 하지 않았어요.")
            return 0
        _write_json(gold_path, {"saved_at": datetime.now().isoformat(timespec="seconds"),
                                "gold": to_gold(items, picks)})
        print(f"저장했어요: {os.path.relpath(gold_path)}")
        return 0


if __name__ == "__main__":
    sys.exit(main())
