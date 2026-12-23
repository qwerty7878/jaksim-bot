"""평가 데이터셋 읽기·검사. 한 줄에 답변 하나 (JSONL).

{"id": "d001", "split": "dev", "question": "cs_basic:1", "answer": "...",
 "human_keys": ["충족", "부분", "미충족"], "human_pass": true, "source": "...", "note": ""}

- question: "<트랙>:<질문 id>". cs_basic은 data/cs_basic.json, cs_advanced는 노션 '백엔드 CS 질문' DB의 번호
- human_keys: 그 질문의 채점 핵심(key) 순서대로 사람이 매긴 충족 여부. 아직이면 null
- human_pass: 사람이 본 합격 여부 (true/false). 아직이면 null
- split: dev(조정·비교용) 또는 test(최종 확인용)
"""

import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_PATH = os.path.join(HERE, "dataset.jsonl")
SPLITS = ("dev", "test")
TRACKS = ("cs_basic", "cs_advanced")
KEY_LABELS = ("충족", "부분", "미충족")
REQUIRED = ("id", "split", "question", "answer", "human_keys", "human_pass")


class DatasetError(ValueError):
    pass


def parse_question(qid: str) -> tuple[str, int]:
    track, _, num = str(qid).partition(":")
    if track not in TRACKS or not num.isdigit():
        raise DatasetError(f"question 형식은 'cs_basic:12' 처럼: {qid!r}")
    return track, int(num)


def validate(rows: list[dict], key_counts: dict | None = None) -> list[dict]:
    """형식 검사. key_counts: {"cs_basic:1": 3, ...} 를 주면 human_keys 길이도 확인"""
    seen = set()
    for n, r in enumerate(rows, 1):
        where = f"{n}번째 줄({r.get('id', '?')})"
        missing = [k for k in REQUIRED if k not in r]
        if missing:
            raise DatasetError(f"{where}: 빠진 칸 {missing}")
        if r["id"] in seen:
            raise DatasetError(f"{where}: id 중복")
        seen.add(r["id"])
        if r["split"] not in SPLITS:
            raise DatasetError(f"{where}: split은 dev 또는 test")
        parse_question(r["question"])
        if not isinstance(r["answer"], str) or not r["answer"].strip():
            raise DatasetError(f"{where}: answer가 비었음")
        if r["human_pass"] not in (None, True, False):
            raise DatasetError(f"{where}: human_pass는 true/false/null")
        if not isinstance(r["human_keys"], list) or any(v not in (None, *KEY_LABELS) for v in r["human_keys"]):
            raise DatasetError(f"{where}: human_keys는 {KEY_LABELS} 또는 null 의 배열")
        if key_counts and r["question"] in key_counts and len(r["human_keys"]) != key_counts[r["question"]]:
            raise DatasetError(f"{where}: human_keys 개수가 채점 핵심 수({key_counts[r['question']]})와 다름")
    # 같은 질문이 dev와 test에 같이 있으면 test가 조정 결과를 미리 본 셈이 된다
    by_q = {}
    for r in rows:
        by_q.setdefault(r["question"], set()).add(r["split"])
    both = sorted(q for q, s in by_q.items() if len(s) > 1)
    if both:
        raise DatasetError(f"같은 질문이 dev와 test에 모두 있음: {both}")
    return rows


def load(path: str = DEFAULT_PATH) -> list[dict]:
    if not os.path.exists(path):
        raise DatasetError(f"{path} 가 없음. eval/dataset.example.jsonl 형식으로 만든다 (git에는 올리지 않음)")
    rows = []
    with open(path, encoding="utf-8") as f:
        for n, line in enumerate(f, 1):
            if line.strip():
                try:
                    rows.append(json.loads(line))
                except ValueError as e:
                    raise DatasetError(f"{n}번째 줄 JSON 오류: {e}") from e
    return rows


def save(rows: list[dict], path: str = DEFAULT_PATH) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    os.replace(tmp, path)


def labeled(r: dict) -> bool:
    return r.get("human_pass") is not None


def progress(rows: list[dict]) -> dict:
    """split별 사람 채점 진행 상황"""
    out = {}
    for s in SPLITS:
        part = [r for r in rows if r["split"] == s]
        out[s] = {"rows": len(part), "pass_labeled": sum(labeled(r) for r in part),
                  "keys_labeled": sum(all(v is not None for v in r["human_keys"]) for r in part)}
    return out
