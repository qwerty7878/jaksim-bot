"""[공부하러 가기]에 보일 CS 기본 질문별 자료 링크를 만든다. 본문은 옮기지 않고 제목과 링크만 담는다.

    python3 -m eval.rag.study_links      # 표준 라이브러리만, 호출 없음 -> data/study_links.json

1. 해설 보기 색인의 핵심별 상위 청크를 문서 단위로 모아 점수를 매긴다 (앞순위일수록 높게).
2. 검색이 엉뚱한 글을 고른 질문은 FIXES 로 바로잡는다. 문서 이름과 소제목을 120문제 모두 보고 정했다
   (Claude가 확인, 사람 검수는 하지 않음). 자료에 없는 주제는 빈 목록이고, 봇은 검색 링크만 보여 준다.
"""
import json
import os
import urllib.parse

from eval.rag.build import DATA, ROOT
from eval.rag.corpus import SOURCES

OUT = os.path.join(ROOT, "data", "study_links.json")
MAX_DOCS = 3
MIN_SHARE = 0.3  # 가장 가까운 글의 점수에 이 비율도 못 미치면 뺀다

IL, JIL = "Interview/Interview List.md", "Interview/[Java] Interview List.md"
DB, DS, NET, JAVA = "Database/README.md", "DataStructure/README.md", "Network/README.md", "Java/README.md"
# 질문 id -> 남길 자동 결과의 위치(숫자) 또는 직접 고른 (파일, 소제목)
FIXES = {
    3: [0, (DS, "Stack")], 9: [(DS, "그래프를 구현하는 두 방법")], 11: [0, 1],
    12: [("Algorithm/MergeSort.md", ""), ("Algorithm/QuickSort.md", "")], 15: [0], 16: [], 20: [1], 25: [0, 2],
    34: [0], 41: [0], 45: [("Web/HTTP Request Methods.md", ""), (NET, "HTTP의 GET과 POST 비교")],
    46: [(NET, "HTTP의 GET과 POST 비교"), 1], 48: [("Web/[Web] REST API.md", ""), 0], 49: [0], 53: [0],
    54: [(DB, "트랜잭션(Transaction)이란 무엇인가?"), 1, 2], 56: [0], 63: [0], 64: [0], 67: [],
    69: [(DB, "트랜잭션을 사용할 때 주의할 점")],
    71: [("Language/[java] 자바 가상 머신(Java Virtual Machine).md", "가비지 컬렉션(Garbage Collection)"),
         (JAVA, "JVM 에 대해서, GC 의 원리")],
    74: [], 75: [(JIL, "추상 클래스와 인터페이스 차이는?"), ("Design Pattern/Template Method Pattern.md", "abstract와 Interface의 차이는?")],
    77: [], 79: [], 84: [0], 86: [("Language/[java] Stream.md", "Optional 클래스")], 88: [0], 92: [0], 94: [0], 96: [0],
    99: [("Development_common_sense/README.md", "TDD 란 무엇인가"), 1], 101: [(IL, "DI(Dependency Injection)")],
    102: [(IL, "DI(Dependency Injection)")], 104: [(DB, "트랜잭션을 사용할 때 주의할 점"), 1], 105: [0], 107: [],
    108: [1, 0], 110: [], 111: [], 117: [0], 119: [], 120: [],
}


def doc_name(path: str) -> str:
    """Web/DNS.md -> DNS, Database/README.md -> Database"""
    parts = path.split("/")
    name = parts[-1].removesuffix(".md")
    return parts[-2] if name == "README" and len(parts) > 1 else name


def _doc(path: str, heading: str, url: str) -> dict:
    name = doc_name(path)
    return {"name": name, "heading": "" if heading in (name, "README", "들어가기 전") else heading, "url": url}


def rank(entry: dict) -> list[dict]:
    docs: dict[str, dict] = {}
    for key in entry["keys"]:
        for i, cid in enumerate(key["chunks"]):
            weight, counted = len(key["chunks"]) - i, set()
            for sid in dict.fromkeys(p["section"] for p in entry["chunks"][cid]):
                sec = entry["sections"][sid]
                d = docs.setdefault(sec["url"], {"score": 0, "titles": {}})
                if sec["url"] not in counted:
                    d["score"] += weight
                    counted.add(sec["url"])
                d["titles"][sec["title"]] = d["titles"].get(sec["title"], 0) + weight
    ranked = sorted(docs.items(), key=lambda x: -x[1]["score"])[:MAX_DOCS]
    return [_doc(urllib.parse.unquote(url.split("/blob/")[1]).split("/", 1)[1],
                 max(d["titles"], key=d["titles"].get).split(" › ")[-1], url)
            for url, d in ranked if d["score"] >= ranked[0][1]["score"] * MIN_SHARE]


def picked(path: str, heading: str, sections: list[dict]) -> dict:
    """직접 고른 자료. 원문에 그 파일과 소제목이 있어야 한다"""
    s = next((s for s in sections if s["file"] == path and (not heading or heading in s["title"].split(" › "))), None)
    if not s:
        raise SystemExit(f"원문에 없음: {path} › {heading}")
    m = SOURCES[s["source"]]
    return _doc(path, heading, f"{m['repo']}/blob/{m['commit']}/{urllib.parse.quote(path)}")


def main():
    with open(os.path.join(DATA, "explain_index.json"), encoding="utf-8") as f:
        entries = json.load(f)["entries"]
    with open(os.path.join(DATA, "sections.json"), encoding="utf-8") as f:
        sections = json.load(f)
    links = {}
    for qid in sorted(entries, key=int):
        auto = rank(entries[qid])
        fix = FIXES.get(int(qid), range(len(auto)))
        links[qid] = [auto[x] if isinstance(x, int) else picked(*x, sections) for x in fix]
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump({"_comment": "eval/rag/study_links.py 가 만든다. MIT 라이선스 저장소의 글 링크 (본문 없음)", "links": links},
                  f, ensure_ascii=False, indent=1)
        f.write("\n")
    print(f"질문 {len(links)}개 · 링크 {sum(map(len, links.values()))}개 · 자료 없음 {sum(not v for v in links.values())}개")


if __name__ == "__main__":
    main()
