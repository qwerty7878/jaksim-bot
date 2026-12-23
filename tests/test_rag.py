import json
import os

import pytest

from eval.rag import label
from eval.rag.bm25 import BM25, tokens
from eval.rag.corpus import SOURCES, split_sections

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_split_sections_keeps_heading_path_and_drops_code():
    md = ("# 운영체제\n\n개요 문단은 짧다\n\n## 교착 상태\n\n> 네 가지 조건이 모두 성립해야 교착 상태가 생긴다. "
          "<br> **상호 배제**, 점유 대기, 비선점, 순환 대기.\n\n```java\nsynchronized(a){}\n```\n"
          "### 회피\n\n은행원 알고리즘은 안전 상태일 때만 자원을 할당해서 교착 상태를 피한다.\n")
    secs = split_sections(md)
    assert [p for p, _ in secs] == [["운영체제", "교착 상태"], ["운영체제", "교착 상태", "회피"]]
    body = secs[0][1]
    assert "synchronized" not in body and "<br>" not in body and "**" not in body
    assert body.startswith("네 가지 조건")


def test_sources_are_mit_only():
    assert set(SOURCES) == {"gyoogle", "jbee"}
    assert all(s["license"].startswith("MIT") for s in SOURCES.values())


def test_bm25_prefers_matching_section():
    docs = ["교착 상태의 네 가지 조건과 은행원 알고리즘", "TCP 연결 종료와 TIME_WAIT 상태", "해시 테이블 부하율"]
    bm = BM25(docs)
    assert bm.top("TIME_WAIT은 왜 필요한가", 1) == [1]
    assert bm.top("교착상태 회피", 1) == [0]
    assert "교착" in tokens("교착상태를")


def test_keys_file_has_20_unique_valid_keys():
    keys = json.load(open(os.path.join(ROOT, "eval", "rag", "keys.json"), encoding="utf-8"))["keys"]
    bank = {q["id"]: q for q in json.load(open(os.path.join(ROOT, "data", "cs_basic.json"), encoding="utf-8"))["questions"]}
    pairs = [(k["q"], k["k"]) for k in keys]
    assert len(pairs) == 20 and len(set(pairs)) == 20
    assert all(0 <= k < len(bank[q]["key"]) for q, k in pairs)


@pytest.mark.parametrize("text,expected", [
    ("1 3", ("pick", [0, 2])), ("3,1,3", ("pick", [0, 2])), (" 0 ", ("none", [])),
    ("B", ("back", None)), ("q", ("quit", None)), ("v2", ("view", 1)),
])
def test_parse_choice(text, expected):
    assert label.parse_choice(text, 5) == expected


@pytest.mark.parametrize("text", ["", "6", "0 1", "v9", "abc"])
def test_parse_choice_errors(text):
    assert label.parse_choice(text, 5)[0] == "error"


def _items():
    cand = [{"section": f"s{i}", "title": f"제목{i}", "source": "gyoogle", "text": "본문 " * 10} for i in range(3)]
    return [{"id": "1:0", "question": "Q1", "key": "K1", "candidates": cand},
            {"id": "2:1", "question": "Q2", "key": "K2", "candidates": cand}]


def test_run_supports_back_view_and_none():
    feed = iter(["9", "1 3", "b", "v2", "2", "0"])
    picks, outs = {}, []
    done = label.run(_items(), picks, inp=lambda _: next(feed), out=outs.append)
    assert done is True
    assert picks == {"1:0": [1], "2:1": []}
    assert any("없는 번호" in o for o in outs)
    gold = label.to_gold(_items(), picks)
    assert gold == {"1:0": ["s1"], "2:1": []}
    assert label.summarize(gold, 2) == {"total": 2, "labeled": 2, "with_match": 1, "no_match": 1, "selected": 1}


def test_run_quit_keeps_partial():
    feed = iter(["2", "q"])
    picks = {}
    assert label.run(_items(), picks, inp=lambda _: next(feed), out=lambda *_: None) is False
    assert picks == {"1:0": [1]}


def test_main_saves_only_after_confirm(tmp_path, monkeypatch, capsys):
    (tmp_path / "candidates.json").write_text(json.dumps({"keys": _items()}), encoding="utf-8")
    monkeypatch.setattr(label, "DATA", str(tmp_path))
    feed = iter(["1", "0", "1"])
    label.main(inp=lambda _: next(feed))
    assert not (tmp_path / "gold.json").exists()
    out = capsys.readouterr().out
    assert "표시한 핵심 2/2개" in out and "고른 구역 합계 1개" in out
    feed = iter(["1", "0", "x", "2"])
    label.main(inp=lambda _: next(feed))
    saved = json.loads((tmp_path / "gold.json").read_text(encoding="utf-8"))["gold"]
    assert saved == {"1:0": ["s0"], "2:1": []}


def test_chunks_pack_sections_of_same_file_only():
    pytest.importorskip("langchain_text_splitters")
    from eval.rag.build import make_chunks
    secs = [{"id": f"a{i}", "source": "gyoogle", "file": "a.md", "title": f"A › {i}", "text": "가" * 120} for i in range(4)]
    secs.append({"id": "b0", "source": "gyoogle", "file": "b.md", "title": "B", "text": "나" * 900})
    docs = make_chunks(secs, 300, 50)
    assert [d.metadata["sections"] for d in docs[:2]] == [["a0", "a1"], ["a2", "a3"]]
    assert all(d.metadata["sections"] == ["b0"] for d in docs[2:]) and len(docs) > 3
    assert docs[0].page_content.startswith("A › 0\n")
