"""'공부하러 가기': 면접에 답하기 전에 읽을 자료 링크. 채널과 무관, AI·외부 호출 없음.

- CS 기본: data/study_links.json 의 질문별 글 (eval/rag/study_links.py 가 만듦)
- CS 심화: 질문이 들어 있는 노션 페이지
- 둘 다 검색 링크를 하나 붙인다. 채점 핵심은 보여 주지 않는다 (답을 외우지 않고 자료를 읽게)
"""
import functools
import json
import os
import urllib.parse

TRACKS = ("cs_basic", "cs_advanced")
PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "study_links.json")


@functools.lru_cache(maxsize=1)
def load_links() -> dict:
    with open(PATH, encoding="utf-8") as f:
        return json.load(f)["links"]


def materials(items: list[dict]) -> list[dict]:
    """그날 CS 질문마다 [{track, title, docs: [{name, heading, url}], search}]. 통과 못 한 질문만, 모두 통과했으면 전부"""
    cs = [it for it in items if it.get("type") == "interview" and it.get("track") in TRACKS]
    out = []
    for it in [i for i in cs if i.get("status") != "done"] or cs:
        docs = []
        if it["track"] == "cs_basic":
            docs = load_links().get(str(it["id"]), [])
        elif it.get("pageId"):
            docs = [{"name": "노션에서 보기", "heading": "", "url": f"https://www.notion.so/{it['pageId'].replace('-', '')}"}]
        out.append({"track": it["track"], "id": it.get("id"), "title": it["title"], "docs": docs,
                    "search": "https://www.google.com/search?" + urllib.parse.urlencode({"q": it["title"][:60]})})
    return out
