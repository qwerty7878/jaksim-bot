"""사람 채점을 터미널에서 입력한다 (JSONL을 직접 고쳐도 된다). AI 점수는 보여 주지 않는다.

    python -m eval.label                # 빈 칸이 있는 답변만 차례로
    python -m eval.label --split test
    python -m eval.label --redo d003    # 이미 채운 답변 다시

핵심마다  y=충족  p=부분  n=미충족,  합격 여부  y/n.  s=이 답변 건너뛰기,  q=저장하고 끝.
한 답변을 끝낼 때마다 저장한다.
"""

import argparse
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from eval import dataset as ds  # noqa: E402

KEY_INPUT = {"y": "충족", "p": "부분", "n": "미충족"}


class Stop(Exception):
    pass


class Skip(Exception):
    pass


def _ask(prompt: str, allowed: dict, read=input):
    while True:
        v = read(prompt).strip().lower()
        if v == "q":
            raise Stop
        if v == "s":
            raise Skip
        if v in allowed:
            return allowed[v]
        print(f"  {'/'.join(allowed)} 중에서 (s=건너뛰기, q=끝)")


def label_row(row: dict, title: str, keys: list[str], read=input, out=print) -> dict:
    out("\n" + "─" * 60)
    out(f"[{row['id']} · {row['split']}] {title}")
    out("\n[답변]\n" + row["answer"] + "\n")
    labels = []
    for i, k in enumerate(keys, 1):
        labels.append(_ask(f"  핵심 {i}. {k}\n    y/p/n > ", KEY_INPUT, read))
    passed = _ask("  합격(면접에서 통과시킬 답)인가요? y/n > ", {"y": True, "n": False}, read)
    return {**row, "human_keys": labels, "human_pass": passed}


def keys_for(qid: str, bank: dict) -> tuple[str, list[str]]:
    track, num = ds.parse_question(qid)
    if track == "cs_basic":
        q = bank[num]
        return q["title"], list(q.get("key") or [])
    raise ds.DatasetError("cs_advanced 핵심은 노션 3줄 요약이라 JSONL에서 직접 채운다")


def main(argv=None, read=input, out=print) -> int:
    from core import interview
    p = argparse.ArgumentParser()
    p.add_argument("--split", choices=ds.SPLITS)
    p.add_argument("--redo", nargs="*", default=[], help="다시 채울 답변 id")
    p.add_argument("--data", default=ds.DEFAULT_PATH)
    a = p.parse_args(argv)
    rows = ds.load(a.data)
    bank = {q["id"]: q for q in interview.load_bank("cs_basic")}
    todo = [i for i, r in enumerate(rows)
            if (not a.split or r["split"] == a.split)
            and (r["id"] in a.redo or (not a.redo and (not ds.labeled(r) or None in r["human_keys"])))]
    done = 0
    for i in todo:
        try:
            title, keys = keys_for(rows[i]["question"], bank)
            rows[i] = label_row(rows[i], title, keys, read, out)
            ds.save(rows, a.data)
            done += 1
        except Skip:
            continue
        except Stop:
            break
        except ds.DatasetError as e:
            out(f"  건너뜀: {e}")
    out(f"\n저장함: {done}개. 진행 상황 {ds.progress(rows)}")
    return done


if __name__ == "__main__":
    main()
