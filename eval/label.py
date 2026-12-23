"""사람 채점을 터미널에서 입력한다 (JSONL을 직접 고쳐도 된다). AI 점수는 보여 주지 않는다.

    python -m eval.label                # 빈 칸이 있는 답변만 차례로
    python -m eval.label --split test
    python -m eval.label --redo d003    # 이미 채운 답변 다시
    python -m eval.label --pass-only    # 합격 여부만 (핵심은 [정답 참고]로 보여 주기만)

기본: 핵심마다  y=충족  p=부분  n=미충족,  합격 여부  y/n.  한 답변을 끝낼 때마다 저장한다.
--pass-only: 합격 여부  1=불합격  2=합격.  끝에 합격·불합격 개수를 보여 주고 저장할지 묻는다
(저장하기 전에는 파일을 바꾸지 않는다).
공통: s=이 답변 건너뛰기,  b=이전 답변으로,  q=끝.  입력 앞뒤 공백은 무시한다.
"""

import argparse
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from eval import dataset as ds  # noqa: E402

KEY_INPUT = {"y": "충족", "p": "부분", "n": "미충족"}
PASS_INPUT = {"y": True, "n": False}
PASS_ONLY_INPUT = {"1": False, "2": True}  # y/n을 헷갈려 잘못 넣는 일이 있어 숫자로 받는다
PASS_QUESTION = "이 답변을 면접에서 통과시키겠습니까? 1=불합격, 2=합격"
CHECK_QUESTION = "이 답변에 틀렸거나 빠진 내용이 있나요?"
SAVE_INPUT = {"1": False, "2": True}


class Stop(Exception):
    pass


class Skip(Exception):
    pass


class Back(Exception):
    pass


def _ask(prompt: str, allowed: dict, read=input):
    while True:
        v = read(prompt).strip().lower()
        if v == "q":
            raise Stop
        if v == "s":
            raise Skip
        if v == "b":
            raise Back
        if v in allowed:
            return allowed[v]
        print(f"  {'/'.join(allowed)} 중에서 입력하세요 (s=건너뛰기, b=이전 답변, q=끝)")


def label_row(row: dict, title: str, keys: list[str], read=input, out=print) -> dict:
    out("\n" + "─" * 60)
    out(f"[{row['id']} · {row['split']}] {title}")
    out("\n[답변]\n" + row["answer"] + "\n")
    labels = []
    for i, k in enumerate(keys, 1):
        labels.append(_ask(f"  핵심 {i}. {k}\n    y/p/n > ", KEY_INPUT, read))
    passed = _ask("  합격(면접에서 통과시킬 답)인가요? y/n > ", PASS_INPUT, read)
    return {**row, "human_keys": labels, "human_pass": passed}


def label_pass(row: dict, title: str, keys: list[str], read=input, out=print) -> dict:
    """합격 여부만 묻는다. 핵심별 칸(human_keys)은 건드리지 않는다"""
    out("\n" + "─" * 60)
    out(f"[{row['id']} · {row['split']}] {title}")
    out(f"\n❓ {CHECK_QUESTION}")
    out("\n[답변]\n" + row["answer"])
    if keys:
        out("\n[정답 참고]\n" + "\n".join(f"  - {k}" for k in keys))
    out("")
    return {**row, "human_pass": _ask(f"  {PASS_QUESTION} > ", PASS_ONLY_INPUT, read)}


def confirm_save(entered: dict, rows: list[dict], read=input, out=print) -> bool:
    """입력한 합격·불합격 개수를 보여 주고 저장할지 묻는다"""
    n_pass = sum(1 for v in entered.values() if v)
    n_fail = len(entered) - n_pass
    out("\n" + "═" * 60)
    out(f"입력한 답변 {len(entered)}개: 합격 {n_pass}개 · 불합격 {n_fail}개")
    while True:
        v = read("저장할까요? 1=저장하지 않음, 2=저장 > ").strip()
        if v in SAVE_INPUT:
            return SAVE_INPUT[v]
        out("  1 또는 2를 입력하세요")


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
    p.add_argument("--pass-only", action="store_true", help="합격 여부만 묻는다 (핵심별 채점은 비워 둔 채)")
    a = p.parse_args(argv)
    rows = ds.load(a.data)
    bank = {q["id"]: q for q in interview.load_bank("cs_basic")}
    unfinished = (lambda r: not ds.labeled(r)) if a.pass_only else \
        (lambda r: not ds.labeled(r) or None in r["human_keys"])
    todo = [i for i, r in enumerate(rows)
            if (not a.split or r["split"] == a.split)
            and (r["id"] in a.redo or (not a.redo and unfinished(r)))]
    shown = {}  # 질문 제목·핵심을 미리 찾아 두고, 못 찾는 답변은 목록에서 뺀다 (b로 돌아갈 때 막히지 않게)
    for i in todo:
        try:
            shown[i] = keys_for(rows[i]["question"], bank)
        except ds.DatasetError as e:
            out(f"  {rows[i]['id']} 건너뜀: {e}")
    todo = [i for i in todo if i in shown]
    if a.pass_only:
        return _pass_only(rows, todo, shown, a.data, read, out)
    saved, pos = set(), 0
    while pos < len(todo):
        i = todo[pos]
        try:
            title, keys = shown[i]
            rows[i] = label_row(rows[i], title, keys, read, out)
            ds.save(rows, a.data)
            saved.add(rows[i]["id"])
            pos += 1
        except Back:  # 이전 답변을 다시 묻는다 (이미 저장한 값은 새 입력으로 바뀜)
            if pos == 0:
                out("  첫 답변이라 돌아갈 곳이 없어요.")
            pos = max(0, pos - 1)
        except Skip:
            pos += 1
        except Stop:
            break
    out(f"\n저장함: {len(saved)}개. 진행 상황 {ds.progress(rows)}")
    return len(saved)


def _pass_only(rows, todo, shown, path, read, out) -> int:
    """합격 여부를 메모리에 모았다가, 끝에 개수를 보여 주고 확인을 받은 뒤에만 저장한다"""
    entered, pos = {}, 0  # 행 번호 -> 합격 여부
    while pos < len(todo):
        i = todo[pos]
        try:
            title, keys = shown[i]
            entered[i] = label_pass(rows[i], title, keys, read, out)["human_pass"]
            pos += 1
        except Back:  # 이전 답변을 다시 묻는다 (새 입력으로 바뀜)
            if pos == 0:
                out("  첫 답변이라 돌아갈 곳이 없어요.")
            pos = max(0, pos - 1)
        except Skip:
            pos += 1
        except Stop:
            break
    if not entered:
        out("\n입력한 답변이 없어 저장하지 않았어요.")
        return 0
    if not confirm_save(entered, rows, read, out):
        out("저장하지 않았어요. 파일은 그대로예요.")
        return 0
    for i, v in entered.items():
        rows[i] = {**rows[i], "human_pass": v}
    ds.save(rows, path)
    out(f"저장함: {len(entered)}개. 진행 상황 {ds.progress(rows)}")
    return len(entered)


if __name__ == "__main__":
    main()
