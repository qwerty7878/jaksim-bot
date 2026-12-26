"""'해설 보기' 색인(eval/rag_data/explain_index.json)을 DynamoDB에 새 항목으로만 넣는다.

  python3 scripts/load_explain_index.py            # 미리보기: 넣을 키 개수·크기, 이미 있는 키 확인 (읽기만)
  python3 scripts/load_explain_index.py --apply    # 저장

- 키는 EXPLAIN#<버전>#... 뿐이다. '키가 없을 때만' 조건으로 써서 이미 있는 항목은 절대 고치지 않는다.
- 중간에 끊기면 다시 실행한다. 이미 있는 항목은 내용이 같은지만 비교하고, 다르면 알리고 끝에 실패로 끝난다.
"""
import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from botocore.exceptions import ClientError  # noqa: E402

from core.repo import Repo, _conditional_failed, _plain  # noqa: E402

PATH = os.path.join(ROOT, "eval", "rag_data", "explain_index.json")
PREFIX = "EXPLAIN#"


def rows(index: dict) -> list[dict]:
    v = index["version"]
    out = [{"PK": f"{PREFIX}{v}#LICENSE", "SK": name, **lic} for name, lic in sorted(index["licenses"].items())]
    out += [{"PK": f"{PREFIX}{v}#{qid}", "SK": "INDEX", **e}
            for qid, e in sorted(index["entries"].items(), key=lambda x: int(x[0]))]
    assert len({(r["PK"], r["SK"]) for r in out}) == len(out), "키 중복"
    return out


def existing(table, items: list[dict]) -> dict:
    """넣을 키 중 이미 있는 항목 (읽기만)"""
    found = {}
    for r in items:
        it = table.get_item(Key={"PK": r["PK"], "SK": r["SK"]}, ConsistentRead=True).get("Item")
        if it:
            found[(r["PK"], r["SK"])] = _plain(it)
    return found


def load(table, items: list[dict]) -> dict:
    n = {"added": 0, "same": 0, "different": []}
    for r in items:
        try:
            table.put_item(Item=r, ConditionExpression="attribute_not_exists(PK)")
            n["added"] += 1
        except ClientError as e:
            if not _conditional_failed(e):
                raise
            old = _plain(table.get_item(Key={"PK": r["PK"], "SK": r["SK"]}, ConsistentRead=True)["Item"])
            if old == r:
                n["same"] += 1
            else:
                n["different"].append(r["PK"])
    return n


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--table", default=os.environ.get("TABLE_NAME", "daily-study-bot"))
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()
    with open(PATH, encoding="utf-8") as f:
        items = rows(json.load(f))
    sizes = [len(json.dumps(r, ensure_ascii=False).encode()) for r in items]
    print(f"넣을 항목 {len(items)}개 · 합계 {sum(sizes) / 1e6:.2f}MB · 가장 큰 항목 {max(sizes) / 1000:.1f}KB (한도 400KB)")
    table = Repo(args.table).table
    if not args.apply:
        print(f"이미 있는 키 {len(existing(table, items))}개. 미리보기만 했어요. 저장하려면 --apply 를 붙이세요.")
        return 0
    n = load(table, items)
    print(f"새로 넣음 {n['added']}개 · 이미 같은 내용 {n['same']}개 · 내용이 달라 그대로 둠 {len(n['different'])}개")
    return 1 if n["different"] else 0


if __name__ == "__main__":
    sys.exit(main())
