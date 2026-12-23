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


def _setup(tmp_path, monkeypatch, n=2):
    items = _items() if n == 2 else [dict(_items()[0], id=f"{i}:0", question=f"Q{i}") for i in range(n)]
    (tmp_path / "candidates.json").write_text(json.dumps({"keys": items}), encoding="utf-8")
    monkeypatch.setattr(label, "DATA", str(tmp_path))
    return items


def _feed(*answers, prompts=None):
    """정해진 답을 차례로 준다. 다 쓰면 실제 input() 처럼 EOFError."""
    it = iter(answers)

    def inp(prompt):
        if prompts is not None:
            prompts.append(prompt)
        try:
            return next(it)
        except StopIteration:
            raise EOFError
    return inp


def test_each_key_is_autosaved_and_quit_resumes(tmp_path, monkeypatch, capsys):
    _setup(tmp_path, monkeypatch)
    label.main(inp=_feed("2", "q"))
    prog = json.loads((tmp_path / "gold.progress.json").read_text(encoding="utf-8"))["gold"]
    assert prog == {"1:0": ["s1"]}
    assert not (tmp_path / "gold.json").exists()
    out = capsys.readouterr().out
    assert out.startswith("2개 중 0개 완료") and "2개 중 1개 완료" in out
    label.main(inp=_feed("0", "y"))  # 이어서: 두 번째 핵심부터
    out = capsys.readouterr().out
    assert out.startswith("2개 중 1개 완료") and "[2/2]" in out and "[1/2]" not in out
    assert "맞는 것 없음(0) 1개" in out and "고른 구역 합계 1개" in out
    saved = json.loads((tmp_path / "gold.json").read_text(encoding="utf-8"))["gold"]
    assert saved == {"1:0": ["s1"], "2:1": []}


def test_ctrl_c_keeps_progress(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    answers = iter(["1"])

    def inp(_):
        try:
            return next(answers)
        except StopIteration:
            raise KeyboardInterrupt
    label.main(inp=inp)
    assert json.loads((tmp_path / "gold.progress.json").read_text(encoding="utf-8"))["gold"] == {"1:0": ["s0"]}


def test_n_keeps_marks_and_allows_editing(tmp_path, monkeypatch, capsys):
    _setup(tmp_path, monkeypatch)
    # 전부 표시 → n → 2번째부터 고침(3번 후보) → y
    prompts = []
    label.main(inp=_feed("1", "0", "x", "n", "2", "3", "y", prompts=prompts))
    out = capsys.readouterr().out
    assert any("y 또는 n" in p for p in prompts) and "표시한 내용은 그대로" in out
    assert any(p.startswith("저장할까요? y=저장, n=계속 수정") for p in prompts)
    saved = json.loads((tmp_path / "gold.json").read_text(encoding="utf-8"))["gold"]
    assert saved == {"1:0": ["s0"], "2:1": ["s2"]}


def test_n_then_enter_keeps_every_mark(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    label.main(inp=_feed("1 2", "0", "n", "", "", "", "y"))
    saved = json.loads((tmp_path / "gold.json").read_text(encoding="utf-8"))["gold"]
    assert saved == {"1:0": ["s0", "s1"], "2:1": []}


def test_rerun_after_all_done_goes_to_save_question(tmp_path, monkeypatch, capsys):
    _setup(tmp_path, monkeypatch)
    label.main(inp=_feed("1", "2"))  # 저장 질문에서 입력이 끊김
    capsys.readouterr()
    assert not (tmp_path / "gold.json").exists()
    label.main(inp=_feed("y"))
    out = capsys.readouterr().out
    assert out.startswith("2개 중 2개 완료") and "[1/2]" not in out
    assert json.loads((tmp_path / "gold.json").read_text(encoding="utf-8"))["gold"] == {"1:0": ["s0"], "2:1": ["s1"]}


def test_force_kill_then_resume(tmp_path):
    """실제 프로세스를 SIGKILL로 강제 종료한 뒤 다시 실행하면 이어서 한다."""
    import signal
    import subprocess
    import sys
    import time
    items = [dict(_items()[0], id=f"{i}:0", question=f"Q{i}") for i in range(3)]
    (tmp_path / "candidates.json").write_text(json.dumps({"keys": items}), encoding="utf-8")
    env = dict(os.environ, RAG_DATA_DIR=str(tmp_path), PYTHONUNBUFFERED="1")
    prog = tmp_path / "gold.progress.json"
    p = subprocess.Popen([sys.executable, "-m", "eval.rag.label"], cwd=ROOT, env=env,
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    p.stdin.write("2\n1 3\n")
    p.stdin.flush()
    deadline = time.time() + 10
    while time.time() < deadline:
        if prog.exists() and len(json.loads(prog.read_text(encoding="utf-8"))["gold"]) == 2:
            break
        time.sleep(0.05)
    p.send_signal(signal.SIGKILL)  # 세 번째 핵심 입력을 기다리는 중에 강제 종료
    p.wait(timeout=5)
    assert p.returncode == -signal.SIGKILL
    assert not (tmp_path / "gold.json").exists()
    r = subprocess.run([sys.executable, "-m", "eval.rag.label"], cwd=ROOT, env=env,
                       input="0\ny\n", capture_output=True, text=True, timeout=10)
    assert r.stdout.startswith("3개 중 2개 완료")
    assert "[3/3]" in r.stdout and "[1/3]" not in r.stdout and "[2/3]" not in r.stdout
    saved = json.loads((tmp_path / "gold.json").read_text(encoding="utf-8"))["gold"]
    assert saved == {"0:0": ["s1"], "1:0": ["s0", "s2"], "2:0": []}


def test_chunks_pack_sections_of_same_file_only():
    pytest.importorskip("langchain_text_splitters")
    from eval.rag.build import make_chunks
    secs = [{"id": f"a{i}", "source": "gyoogle", "file": "a.md", "title": f"A › {i}", "text": "가" * 120} for i in range(4)]
    secs.append({"id": "b0", "source": "gyoogle", "file": "b.md", "title": "B", "text": "나" * 900})
    docs = make_chunks(secs, 300, 50)
    assert [d.metadata["sections"] for d in docs[:2]] == [["a0", "a1"], ["a2", "a3"]]
    assert all(d.metadata["sections"] == ["b0"] for d in docs[2:]) and len(docs) > 3
    assert docs[0].page_content.startswith("A › 0\n")
