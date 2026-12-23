import json
import urllib.error

import pytest

from eval.rag import check, judge


def _item(kid="1:0", n=3):
    return {"id": kid, "question": f"질문 {kid}", "key": f"핵심 {kid}", "candidates": [
        {"section": f"{kid}-s{i}", "title": f"제목 {i}", "source": "gyoogle",
         "text": f"구역 {i} 본문입니다.\n교착 상태는  네 가지 조건이 모두 성립할 때 생긴다. 끝 {i}"} for i in range(n)]}


def test_prompt_has_full_text_but_no_rank_or_answer():
    it = _item()
    p = judge.build_prompt(it)
    assert all(c["text"] in p for c in it["candidates"])
    assert "section" not in p and "1:0-s" not in p and "gyoogle" not in p
    assert "순위" not in p and "BM25" not in p


def test_quote_must_appear_in_that_candidate():
    it = _item()
    raw = {"selections": [
        {"candidate": 1, "quote": "교착 상태는 네 가지 조건이 모두 성립할 때 생긴다."},  # 공백 차이만 → 유효
        {"candidate": 2, "quote": "교착 상태는 조건 네 개가 있으면 생긴다."},           # 고쳐 씀 → 무효
        {"candidate": 3, "quote": "끝 2"},                                         # 너무 짧음
        {"candidate": 9, "quote": "교착 상태는 네 가지 조건이"},                      # 없는 번호
    ]}
    r = judge.check_selections(it, raw)
    assert list(r["valid"]) == ["1:0-s0"]
    assert [x["reason"] for x in r["invalid"]] == ["인용이 본문에 없음", "인용이 너무 짧음", "없는 후보 번호"]
    assert judge.check_selections(it, {"oops": 1})["valid"] == {}


def test_quote_from_other_candidate_is_invalid():
    it = _item()
    it["candidates"][1]["text"] = "전혀 다른 내용만 있는 본문입니다."
    r = judge.check_selections(it, {"selections": [{"candidate": 2, "quote": "교착 상태는 네 가지 조건이 모두 성립할 때 생긴다."}]})
    assert r["valid"] == {} and r["invalid"][0]["reason"] == "인용이 본문에 없음"


def _http(code, body=b"{}"):
    import io
    return urllib.error.HTTPError("u", code, "x", {}, io.BytesIO(body))


def test_judge_retries_same_provider_only_and_counts_calls():
    calls = []

    def flaky(prompt):
        calls.append(prompt)
        if len(calls) == 1:
            raise _http(503)
        return {"selections": []}
    b = judge.Budget(60)
    r = judge.judge_one("gemini", _item(), b, call=flaky, sleep=lambda s: None, log=lambda *_: None)
    assert r["ok"] and r["attempts"] == 2 and r["errors"] == ["busy"] and b.used == 2


def test_judge_failure_is_not_replaced_by_other_ai():
    def broken(prompt):
        raise TimeoutError("timed out")
    b = judge.Budget(60)
    r = judge.judge_one("openai", _item(), b, call=broken, sleep=lambda s: None, log=lambda *_: None)
    assert r == {"ok": False, "attempts": 3, "errors": ["timeout"] * 3, "valid": {}, "invalid": []}
    assert b.used == 3


def test_budget_is_a_hard_cap():
    b = judge.Budget(1)
    ok = judge.judge_one("openai", _item(), b, call=lambda p: {"selections": []}, log=lambda *_: None)
    assert ok["ok"] and b.used == 1
    r = judge.judge_one("gemini", _item(), b, call=lambda p: pytest.fail("호출되면 안 됨"), log=lambda *_: None)
    assert not r["ok"] and r["errors"] == ["budget_exhausted"] and b.used == 1


def test_billing_error_stops():
    b = judge.Budget(60)
    with pytest.raises(SystemExit):
        judge.judge_one("openai", _item(), b, call=lambda p: (_ for _ in ()).throw(_http(429, b"insufficient_quota")),
                        sleep=lambda s: None, log=lambda *_: None)
    assert b.used == 1


def _res(valid, ok=True):
    return {"ok": ok, "attempts": 1, "errors": [], "valid": {s: "인용" for s in valid}, "invalid": []}


def test_agreement_counts():
    items = [_item("1:0"), _item("2:0")]
    results = {"1:0": {"openai": _res(["1:0-s0"]), "gemini": _res(["1:0-s0"])},
               "2:0": {"openai": _res(["2:0-s0", "2:0-s1"]), "gemini": _res(["2:0-s1"])}}
    ag = judge.agreement(results, items)
    assert ag["keys_exact_agree"] == 1 and ag["exact_agree_ids"] == ["1:0"]
    assert (ag["both_yes"], ag["openai_only"], ag["gemini_only"], ag["both_no"]) == (2, 1, 0, 3)
    assert ag["candidate_agreement"] == round(5 / 6, 4)


def _judge(n_agree=7, n_disagree=2):
    items, results = [], {}
    for i in range(n_agree + n_disagree):
        it = _item(f"{i}:0")
        items.append(it)
        if i < n_agree:
            v = [] if i == 0 else [f"{i}:0-s1"]
            results[it["id"]] = {"openai": _res(v), "gemini": _res(v)}
        elif i == n_agree:
            results[it["id"]] = {"openai": _res([f"{i}:0-s0"]), "gemini": _res([f"{i}:0-s2"])}
        else:
            results[it["id"]] = {"openai": _res([f"{i}:0-s0"]), "gemini": _res([], ok=False)}
    return {"created_at": "t1", "calls_used": 18, "models": {}, "results": results,
            "agreement": judge.agreement(results, items)}, items


def test_review_items_cover_all_disagreements_plus_5_agreed_without_provider():
    j, items = _judge()
    rev, groups = check.build_items(j, items)
    assert groups["disagree"] == ["7:0", "8:0"] and len(groups["agreed_sample"]) == 5
    keys = {r["key_id"] for r in rev}
    assert set(groups["disagree"]) <= keys and keys == set(groups["disagree"]) | set(groups["agreed_sample"])
    assert all("openai" not in json.dumps(r) and "gemini" not in json.dumps(r) for r in rev)
    assert [r["section"] for r in rev if r["key_id"] == "7:0"] == ["7:0-s0", "7:0-s2"]
    assert rev == check.build_items(j, items)[0]  # 같은 순서로 다시 만들어짐(이어서 하기)


def test_make_gold_uses_human_answers_for_reviewed_keys():
    j, items = _judge()
    rev, groups = check.build_items(j, items)
    answers = {f"{r['key_id']}|{r.get('section', 'none')}": "y" for r in rev}
    answers["7:0|7:0-s2"] = "n"
    if "0:0" in groups["agreed_sample"]:
        answers["0:0|none"] = "n"
    gold, disputed = check.make_gold(j, items, answers, groups)
    assert gold["7:0"] == ["7:0-s0"] and gold["8:0"] == ["8:0-s0"]
    unreviewed = [k for k in groups["agreed"] if k not in groups["agreed_sample"]]
    assert all(gold[k] == sorted(j["results"][k]["openai"]["valid"]) for k in unreviewed)
    assert disputed == (["0:0"] if "0:0" in groups["agreed_sample"] else [])


def test_check_main_autosaves_resumes_and_saves(tmp_path, monkeypatch, capsys):
    j, items = _judge()
    (tmp_path / "candidates.json").write_text(json.dumps({"keys": items}), encoding="utf-8")
    (tmp_path / "judge.json").write_text(json.dumps(j), encoding="utf-8")
    monkeypatch.setattr(check, "DATA", str(tmp_path))
    rev, _ = check.build_items(j, items)
    total = len(rev)

    def feed(*a):
        it = iter(a)

        def inp(_):
            try:
                return next(it)
            except StopIteration:
                raise EOFError
        return inp
    check.main(inp=feed("y", "x", "n"))  # 2개 답하고 끊김
    out = capsys.readouterr().out
    assert out.startswith(f"{total}개 중 0개 완료") and f"{total}개 중 2개 완료" in out
    assert not (tmp_path / "gold.json").exists()
    check.main(inp=feed(*(["y"] * (total - 2)), "n", "", *([""] * total), "y"))
    out = capsys.readouterr().out
    assert out.startswith(f"{total}개 중 2개 완료")
    g = json.loads((tmp_path / "gold.json").read_text(encoding="utf-8"))
    assert g["method"] == "AI 교차 판정(GPT·Gemini) + 사람 일부 확인"
    s = json.loads((tmp_path / "check_summary.json").read_text(encoding="utf-8"))
    assert s["human"]["answered"] == total and s["agreement"]["keys_exact_agree"] == 7
