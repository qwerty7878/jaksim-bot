"""평가 도구(eval/): 데이터 형식 검사 · 지표 · 측정 흐름 (AI 호출 없이)"""
import json
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from eval import dataset as ds  # noqa: E402
from eval import label, run  # noqa: E402
from eval.metrics import summarize  # noqa: E402


def row(rid="d001", split="dev", q="cs_basic:1", passed=None, keys=None, answer="배열은 연속 메모리라 접근이 O(1)입니다."):
    return {"id": rid, "split": split, "question": q, "answer": answer,
            "human_keys": keys if keys is not None else [None, None, None], "human_pass": passed}


def write(tmp_path, rows):
    p = tmp_path / "dataset.jsonl"
    p.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    return str(p)


def test_example_file_is_valid_and_dataset_is_gitignored():
    with open(os.path.join(ROOT, "eval", "dataset.example.jsonl"), encoding="utf-8") as f:
        ds.validate([json.loads(line) for line in f if line.strip()])
    ignore = open(os.path.join(ROOT, ".gitignore"), encoding="utf-8").read().split()
    assert "eval/dataset.jsonl" in ignore and "eval/results/" in ignore


def test_build_script_does_not_package_eval():
    build = open(os.path.join(ROOT, "scripts", "build.sh"), encoding="utf-8").read()
    assert "eval" not in build and "requirements-eval" not in build


@pytest.mark.parametrize("bad, msg", [
    ({"split": "train"}, "split"),
    ({"question": "cs:1"}, "question"),
    ({"human_pass": "yes"}, "human_pass"),
    ({"human_keys": ["좋음", None, None]}, "human_keys"),
    ({"answer": " "}, "answer"),
])
def test_validate_rejects_bad_rows(bad, msg):
    with pytest.raises(ds.DatasetError, match=msg):
        ds.validate([{**row(), **bad}])


def test_validate_rejects_same_question_in_dev_and_test_and_wrong_key_count():
    with pytest.raises(ds.DatasetError, match="dev와 test"):
        ds.validate([row("d1"), row("t1", split="test")])
    with pytest.raises(ds.DatasetError, match="개수"):
        ds.validate([row(keys=[None, None])], {"cs_basic:1": 3})
    with pytest.raises(ds.DatasetError, match="중복"):
        ds.validate([row("d1"), row("d1", q="cs_basic:2")])


def test_summarize_metrics():
    calls = [  # d1: 사람 합격, AI 80·60·80 / d2: 사람 불합격, AI 50·50·실패 / d3: 사람 미채점
        {"row": "d1", "score": 80, "passed": True, "seconds": 2.0},
        {"row": "d1", "score": 60, "passed": False, "seconds": 4.0},
        {"row": "d1", "score": 80, "passed": True, "seconds": 3.0},
        {"row": "d2", "score": 50, "passed": False, "seconds": 1.0},
        {"row": "d2", "score": 50, "passed": False, "seconds": 5.0},
        {"row": "d2", "score": None, "passed": None, "seconds": 45.0, "error": "timeout"},
        {"row": "d3", "score": 90, "passed": True, "seconds": 2.0},
    ]
    m = summarize(calls, {"d1": True, "d2": False, "d3": None})
    assert m["calls"] == 7 and m["failed_calls"] == 1 and m["errors"] == {"timeout": 1}
    assert m["labeled_calls"] == 5 and m["pass_agreement"] == 0.8  # d1의 60점 한 번만 틀림
    assert m["pass_agreement_majority"] == 1.0
    assert m["false_fail_calls"] == 1 and m["false_pass_calls"] == 0
    assert m["pass_flip_rows"] == 1
    assert m["score_std_max"] == 9.43 and m["score_std_mean"] == 4.71  # pstdev(80,60,80), pstdev(50,50)
    assert m["score_range_mean"] == 10.0
    assert m["seconds_mean"] == 2.83 and m["seconds_p50"] == 2.0 and m["seconds_p95"] == 5.0  # 실패 호출 제외


def test_test_split_needs_final_and_dry_run_makes_no_calls(tmp_path, capsys):
    path = write(tmp_path, [row(), row("t1", split="test", q="cs_basic:2")])
    with pytest.raises(SystemExit):
        run.main(["--split", "test", "--data", path], ask=lambda *a, **k: pytest.fail("호출되면 안 됨"))
    assert "--final" in capsys.readouterr().err
    logs = []
    assert run.main(["--split", "dev", "--data", path], ask=lambda *a, **k: pytest.fail("호출되면 안 됨"),
                    log=logs.append) is None
    assert "호출 5번" in logs[0]


def test_run_uses_production_prompt_and_saves_baseline(tmp_path, monkeypatch):
    monkeypatch.setattr(run, "RESULTS_DIR", str(tmp_path / "results"))
    monkeypatch.setattr(run, "BASELINE_DIR", str(tmp_path / "baselines"))
    path = write(tmp_path, [row("d1", passed=True), row("d2", q="cs_basic:3", passed=False,
                                                         answer="스택은 LIFO, 큐는 FIFO 구조입니다. 끝.")])
    prompts, scores = [], iter([85, 40, 65, 40])

    def ask(prompt, spec, used):
        prompts.append(prompt)
        used["provider"] = "fake"
        return {"score": next(scores), "good": "", "missing": [], "model_answer": "", "followup": ""}

    summary = run.main(["--split", "dev", "--repeats", "2", "--data", path, "--yes", "--save-baseline"],
                       ask=ask, log=lambda *a: None)
    assert len(prompts) == 4 and "CS 기본기" in prompts[0] and "배열과 연결 리스트" in prompts[0]
    assert summary["metrics"]["pass_agreement"] == 0.75 and summary["grader"] == run.GRADER
    base = json.load(open(tmp_path / "baselines" / "dev.json", encoding="utf-8"))
    assert base["rows"]["d1"] == {"human_pass": True, "scores": [85, 65], "errors": 0}
    assert "answer" not in json.dumps(base["rows"])  # 기준값에는 답변 원문이 없다
    result = next((tmp_path / "results").iterdir()).read_text(encoding="utf-8")
    assert "LIFO" not in result and "배열은 연속" not in result

    with pytest.raises(SystemExit):  # 이미 있는 기준값은 --overwrite 없이 덮어쓰지 않는다
        run.main(["--split", "dev", "--data", path, "--yes", "--save-baseline"], ask=ask, log=lambda *a: None)


def test_baseline_requires_all_human_labels(tmp_path):
    path = write(tmp_path, [row("d1", passed=True), row("d2", q="cs_basic:3")])
    with pytest.raises(SystemExit):
        run.main(["--split", "dev", "--data", path, "--yes", "--save-baseline"],
                 ask=lambda *a, **k: pytest.fail("호출되면 안 됨"), log=lambda *a: None)


def test_failed_ai_call_is_recorded_not_raised(tmp_path, monkeypatch):
    monkeypatch.setattr(run, "RESULTS_DIR", str(tmp_path / "results"))
    path = write(tmp_path, [row("d1", passed=True)])

    def broken(prompt, spec, used):
        raise run.review.ReviewError("timeout")

    s = run.main(["--split", "dev", "--repeats", "1", "--data", path, "--yes"], ask=broken, log=lambda *a: None)
    assert s["metrics"]["failed_calls"] == 1 and s["metrics"]["errors"] == {"timeout": 1}


def test_recording_ask_reports_provider_and_restores(monkeypatch):
    monkeypatch.setitem(run.review.PROVIDERS, "openai", ("OPENAI_API_KEY", lambda p, **k: (_ for _ in ()).throw(
        run.review.ReviewError("busy"))))
    monkeypatch.setitem(run.review.PROVIDERS, "gemini", ("GEMINI_API_KEY", lambda p, **k: {"score": 1}))
    monkeypatch.setenv("OPENAI_API_KEY", "k")
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    before = dict(run.review.PROVIDERS)
    used = {}
    assert run.recording_ask("p", {"score": "integer"}, used) == {"score": 1}
    assert used == {"provider": "gemini", "tries": 2, "failed": ["openai:busy"]}
    assert run.review.PROVIDERS == before


def test_label_cli_fills_and_saves(tmp_path):
    path = write(tmp_path, [row("d1"), row("d2", q="cs_basic:3")])
    answers = iter(["y", "p", "x", "n", "y", "s"])  # d1: 충족·부분·(잘못 입력)·미충족·합격 / d2 건너뜀
    done = label.main(["--data", path], read=lambda prompt: next(answers), out=lambda *a: None)
    rows = ds.load(path)
    assert done == 1 and rows[0]["human_keys"] == ["충족", "부분", "미충족"] and rows[0]["human_pass"] is True
    assert rows[1]["human_pass"] is None


def test_label_pass_only_shows_reference_and_keeps_key_labels(tmp_path):
    path = write(tmp_path, [row("d1"), row("d2", q="cs_basic:3", keys=["충족", None, None])])
    shown, prompts = [], []
    answers = iter(["  2 ", "1\t", "2"])  # d1 합격, d2 불합격 (앞뒤 공백 무시), 끝에 2=저장

    def read(prompt):
        prompts.append(prompt)
        return next(answers)

    done = label.main(["--data", path, "--pass-only"], read=read, out=shown.append)
    rows = ds.load(path)
    assert done == 2 and [r["human_pass"] for r in rows] == [True, False]
    assert rows[0]["human_keys"] == [None, None, None] and rows[1]["human_keys"] == ["충족", None, None]
    assert all("이 답변을 면접에서 통과시키겠습니까? 1=불합격, 2=합격" in p for p in prompts[:2])
    text = "\n".join(shown)
    assert "[정답 참고]" in text and "배열은 연속 메모리라 인덱스 접근 O(1)" in text
    # 틀렸거나 빠진 내용을 묻는 문장이 답변보다 먼저 나온다
    assert text.index("이 답변에 틀렸거나 빠진 내용이 있나요?") < text.index("[답변]")
    assert "합격 1개 · 불합격 1개" in text


def test_label_pass_only_rejects_y_n_and_does_not_save_without_confirm(tmp_path):
    path = write(tmp_path, [row("d1"), row("d2", q="cs_basic:3")])
    before = open(path, encoding="utf-8").read()
    answers = iter(["y", "n", "2", "2", "3", "1"])  # y/n은 받지 않음 → 2, 2 / 저장 질문에 3(잘못)→1=저장 안 함
    shown = []
    assert label.main(["--data", path, "--pass-only"], read=lambda p: next(answers), out=shown.append) == 0
    assert open(path, encoding="utf-8").read() == before  # 확인 전에는 파일을 바꾸지 않는다
    assert "합격 2개 · 불합격 0개" in "\n".join(shown)


def test_label_b_goes_back_to_previous_answer(tmp_path):
    path = write(tmp_path, [row("d1"), row("d2", q="cs_basic:3"), row("d3", q="cs_basic:5")])
    # d1에서 b(돌아갈 곳 없음) → d1 2 → d2에서 b → d1 다시 1 → d2 2 → d3에서 b → d2 다시 1 → d3 2 → 저장 2
    answers = iter(["b", "2", "b", "1", "2", "b", "1", "2", "2"])
    shown = []
    done = label.main(["--data", path, "--pass-only"], read=lambda p: next(answers), out=shown.append)
    rows = ds.load(path)
    assert done == 3 and [r["human_pass"] for r in rows] == [False, False, True]
    assert any("돌아갈 곳이 없어요" in s for s in shown)


def test_baseline_saved_with_pass_labels_only(tmp_path, monkeypatch):
    """핵심별 채점(human_keys)이 비어 있어도 합격 일치율 기준값은 측정·저장된다"""
    monkeypatch.setattr(run, "RESULTS_DIR", str(tmp_path / "results"))
    monkeypatch.setattr(run, "BASELINE_DIR", str(tmp_path / "baselines"))
    path = write(tmp_path, [row("d1", passed=True), row("d2", q="cs_basic:3", passed=False)])
    scores = iter([90, 30])
    s = run.main(["--split", "dev", "--repeats", "1", "--data", path, "--yes", "--save-baseline"],
                 ask=lambda p, spec, used: {"score": next(scores)}, log=lambda *a: None)
    assert s["metrics"]["pass_agreement"] == 1.0 and (tmp_path / "baselines" / "dev.json").exists()


def test_run_log_hides_per_answer_scores_and_rescore_needs_no_ai(tmp_path, monkeypatch):
    """화면에는 답변별 점수가 안 나오고, 나중에 사람이 채점하면 저장된 결과로 일치율을 계산한다"""
    from eval import rescore
    monkeypatch.setattr(run, "RESULTS_DIR", str(tmp_path / "results"))
    monkeypatch.setattr(run, "BASELINE_DIR", str(tmp_path / "baselines"))
    path = write(tmp_path, [row("d1"), row("d2", q="cs_basic:3")])
    scores = iter([87, 33, 61, 33])
    logs = []
    run.main(["--split", "dev", "--repeats", "2", "--data", path, "--yes"],
             ask=lambda p, spec, used: {"score": next(scores)}, log=logs.append)
    per_call = [line for line in logs if line.startswith("  [")]
    assert len(per_call) == 4 and not any(s in line for line in per_call for s in ("87", "33", "61"))
    saved = json.loads(next((tmp_path / "results").iterdir()).read_text(encoding="utf-8"))
    assert saved["rows"]["d1"]["scores"] == [87, 61] and saved["rows"]["d1"]["passed"] == [True, False]
    assert saved["metrics"]["pass_agreement"] is None  # 사람 채점 전

    rows = ds.load(path)  # 사람이 채점
    rows[0]["human_pass"], rows[1]["human_pass"] = True, False
    ds.save(rows, path)
    out = []
    m = rescore.main(["--latest", "dev", "--data", path], log=out.append)
    assert m["pass_agreement"] == 0.75 and m["labeled_calls"] == 4
    assert not any('"scores"' in line or "[87" in line for line in out)  # 답변별 점수는 출력하지 않는다

    m = rescore.main(["--latest", "dev", "--data", path, "--save-baseline"], log=lambda *a: None)
    base = json.load(open(tmp_path / "baselines" / "dev.json", encoding="utf-8"))
    assert base["metrics"]["pass_agreement"] == 0.75 and base["rows"]["d2"]["scores"] == [33, 33]

    rows[0]["answer"] += " 수정"  # 측정 뒤 답변이 바뀌면 그 줄은 뺀다
    ds.save(rows, path)
    m = rescore.main(["--latest", "dev", "--data", path], log=lambda *a: None)
    assert m["labeled_calls"] == 2


def test_rescore_baseline_refuses_partial_results(tmp_path, monkeypatch):
    from eval import rescore
    monkeypatch.setattr(run, "RESULTS_DIR", str(tmp_path / "results"))
    monkeypatch.setattr(run, "BASELINE_DIR", str(tmp_path / "baselines"))
    path = write(tmp_path, [row("d1", passed=True), row("d2", q="cs_basic:3", passed=False)])
    run.main(["--split", "dev", "--repeats", "1", "--limit", "1", "--data", path, "--yes"],
             ask=lambda p, spec, used: {"score": 80}, log=lambda *a: None)
    assert rescore.main(["--latest", "dev", "--data", path], log=lambda *a: None)["pass_agreement"] == 1.0
    with pytest.raises(SystemExit):
        rescore.main(["--latest", "dev", "--data", path, "--save-baseline"], log=lambda *a: None)


def test_rate_limited_call_waits_and_retries(tmp_path, monkeypatch):
    monkeypatch.setattr(run, "RESULTS_DIR", str(tmp_path / "results"))
    path = write(tmp_path, [row("d1")])
    tries, waits = iter([run.review.ReviewError("rate_limited"), run.review.ReviewError("rate_limited"), None]), []

    def ask(prompt, spec, used):
        e = next(tries)
        if e:
            raise e
        return {"score": 80}

    monkeypatch.setattr(run.time, "sleep", waits.append)
    s = run.main(["--split", "dev", "--repeats", "1", "--data", path, "--yes"], ask=ask, log=lambda *a: None)
    assert waits == [10, 20] and s["metrics"]["failed_calls"] == 0


def test_v2_grader_records_key_verdicts_and_scores_in_code(tmp_path, monkeypatch):
    from eval import keygrade
    monkeypatch.setattr(run, "RESULTS_DIR", str(tmp_path / "results"))
    ans = "배열은 연속 메모리라 접근이 O(1)입니다. 연결 리스트는 따라가야 해서 O(N)입니다."
    path = write(tmp_path, [row("d1", passed=True, answer=ans)])
    specs = []

    def ask(prompt, spec, used):
        specs.append(spec)
        return {"key_status": ["충족", "충족", "핵심만"],
                "key_evidence": ["연속 메모리라 접근이 O(1)", "따라가야 해서 O(N)", "답변에 없는 근거 문장"],
                "wrong_claims": [], "good": "", "model_answer": "", "followup": ""}

    s = run.main(["--split", "dev", "--repeats", "1", "--data", path, "--yes", "--grader", "v2", "--tag", "try1"],
                 ask=ask, log=lambda *a: None)
    assert specs == [keygrade.KEY_SPEC] and s["grader"] == keygrade.PROMPT_VERSION
    f = next((tmp_path / "results").iterdir())
    assert "-v2-try1-dev" in f.name
    call = json.loads(f.read_text(encoding="utf-8"))["calls"][0]
    assert call["keys"]["statuses"] == ["충족", "충족", "미충족"] and call["keys"]["unverified"] == [2]
    assert call["score"] == 67 and call["passed"] is False
