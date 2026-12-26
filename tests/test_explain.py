"""해설 보기: 근거 확인, 출처·MIT 고지, 버튼 흐름 / AI 판정만으로 만든 정답과 적중률"""
import datetime as dt
import json

import pytest

from channels import discord
from core import explain
from eval.rag import examples, gold_ai
from eval.rag.judge import Budget
from fakes import HubRepoFake
from scripts import load_explain_index as loader
from test_discord_handler import _event, handler_module as h
from test_tenancy import repo  # noqa: F401 - 실제 Repo + moto

D = dt.date(2026, 12, 26)
Q = explain.question_of(29)  # 뮤텍스와 세마포어
TEXT = "세마포어는 카운터를 두어\n여러 스레드가 동시에 접근하는 것을 허용한다."
URL = "https://github.com/x/y/blob/abc/Computer%20Science/OS.md"
LIC = {"name": "MIT License", "copyright": "Copyright (c) 2019 Someone", "url": "https://github.com/x/y/blob/abc/LICENSE"}
ENTRY = {"qid": 29, "keys": [{"text": t, "chunks": ["7", "8"] if i == 1 else []} for i, t in enumerate(Q["key"])],
         "chunks": {"7": [{"section": "s1", "text": "뮤텍스는 한 번에 하나만 접근한다."}, {"section": "s2", "text": TEXT}],
                    "8": [{"section": "s2", "text": TEXT}]},
         "sections": {"s1": {"title": "OS › 뮤텍스", "source": "g", "url": URL},
                      "s2": {"title": "OS › [세마포어]", "source": "g", "url": URL}},
         "licenses": {"g": LIC}}
INDEX = {"version": explain.INDEX_VERSION, "licenses": {"g": {**LIC, "text": "MIT License 전문"}}, "entries": {"29": ENTRY}}
GOOD = {"supported": "yes", "evidence": 2, "quote": "세마포어는 카운터를 두어 여러 스레드가 동시에 접근하는 것을 허용한다.",
        "explanation": "세마포어는 카운터로 동시에 들어올 수 있는 수를 정합니다."}


def ask(result):
    return lambda prompt, spec: result


def test_explanation_shows_quote_source_and_mit_notice():
    prompts = []
    v = explain.explain(ENTRY, 29, 1, lambda p, spec: prompts.append(p) or GOOD)
    assert v["ok"] and v["title"] == "OS › [세마포어]"
    assert prompts[0].count(TEXT) == 1 and "<근거 3>" not in prompts[0]  # 겹친 청크의 같은 글은 한 번만
    assert "그 근거 하나의 본문에 있는 내용만" in prompts[0]  # 출처를 하나만 표시하므로 다른 글을 섞지 않게
    msg = discord.explain_message(v)["content"]
    assert Q["key"][1] in msg and GOOD["explanation"] in msg and f"> {GOOD['quote']}" in msg
    assert f"[OS › (세마포어)](<{URL}>)" in msg
    assert "MIT License · Copyright (c) 2019 Someone" in msg and "blob/abc/LICENSE" in msg


@pytest.mark.parametrize("change,reason", [
    ({"supported": "no"}, "insufficient"),
    ({"quote": "세마포어는 정수 카운터로 N개까지 허용한다."}, "quote_not_found"),  # 고쳐 쓴 인용
    ({"evidence": 1}, "quote_not_found"),                                       # 다른 근거의 문장
    ({"quote": "카운터"}, "quote_not_found"),                                    # 너무 짧음
    ({"evidence": 9}, "bad_evidence"), ({"explanation": " "}, "empty")])
def test_no_explanation_without_verified_evidence(change, reason):
    v = explain.explain(ENTRY, 29, 1, ask({**GOOD, **change}))
    assert not v["ok"] and v["reason"] == reason and "explanation" not in v
    msg = discord.explain_message(v)["content"]
    assert "해설을 만들지 않았어요" in msg and GOOD["explanation"] not in msg


def test_no_evidence_means_no_ai_call():
    def never(*a, **k):
        raise AssertionError("AI를 부르면 안 된다")
    assert explain.explain(ENTRY, 29, 0, never)["reason"] == "insufficient"
    # 색인이 없거나, 색인을 만든 뒤 핵심 문장이 바뀌었으면 옛 근거로 해설하지 않는다
    stale = {**ENTRY, "keys": [{**k, "text": "옛 핵심"} for k in ENTRY["keys"]]}
    assert [explain.explain(e, 29, 1, never)["reason"] for e in (None, stale)] == ["not_found"] * 2
    assert explain.explain(ENTRY, 29, 99, never)["reason"] == "not_found"


def test_message_fits_discord_limit():
    lic = {k: "가" * 100 for k in ("name", "copyright", "url")}
    v = {"ok": True, "key": "가" * 70, "explanation": "나" * 3000, "quote": "다" * 3000, "title": "라" * 500,
         "url": "https://github.com/" + "a" * 250, "license": lic}
    msg = discord.explain_message(v)["content"]
    assert len(msg) <= 2000 and msg.endswith("확인해 주세요")  # 고지가 잘리지 않는다


def test_quota_is_separate_five_a_day_and_refunded_on_failure(repo):  # repo: 실제 저장소 코드 + 가짜 DynamoDB
    loader.load(repo.table, loader.rows(INDEX))
    uid = repo.ensure_user("42")
    used = lambda a: int((repo.table.get_item(Key={"PK": f"USER#{uid}", "SK": f"USAGE#{D}"}).get("Item") or {}).get(a, 0))  # noqa: E731
    go = lambda a, k=1: explain.request("42", 29, k, repo, a, D)  # noqa: E731

    def boom(*a, **k):
        raise RuntimeError("busy")
    assert "응답하지 않아요" in go(boom)["note"] and used("explainCalls") == 0
    assert go(ask({**GOOD, "quote": "본문에 없는 인용문입니다"}))["reason"] == "quote_not_found"
    assert "찾지 못했어요" in go(boom, 99)["note"] and used("explainCalls") == 0  # 실패는 모두 환불
    assert go(ask({**GOOD, "supported": "no"}))["reason"] == "insufficient" and used("explainCalls") == 1
    assert all(go(ask(GOOD))["ok"] for _ in range(4)) and used("explainCalls") == 5
    assert "5회를 다 썼어요" in go(boom)["note"] and used("explainCalls") == 5
    assert used("aiCalls") == 0 and repo.consume_ai_quota(uid, D, 1)  # 채점 횟수는 그대로
    assert go(ask(GOOD)).get("note") and explain.request("42", 29, 1, repo, ask(GOOD), D + dt.timedelta(days=1))["ok"]
    assert "등록" in explain.request("99", 29, 1, repo, boom, D)["note"]


def test_menu_only_for_cs_basic_with_index(repo):
    assert explain.key_options("cs_basic", 29, repo) == []
    loader.load(repo.table, loader.rows(INDEX))
    assert explain.key_options("cs_basic", 29, repo) == Q["key"]
    assert explain.key_options("cs_basic", 1, repo) == [] == explain.key_options("personality", 29, repo)


def test_loader_only_adds_new_keys(repo):
    repo.ensure_user("42")
    scan = lambda: {(i["PK"], i["SK"]): i for i in repo.table.scan()["Items"]}  # noqa: E731
    rows, before = loader.rows(INDEX), scan()
    assert all(r["PK"].startswith("EXPLAIN#v1#") for r in rows) and loader.existing(repo.table, rows) == {}
    assert loader.load(repo.table, rows) == {"added": 2, "same": 0, "different": []}
    after = scan()
    assert {k: after[k] for k in before} == before and len(after) == len(before) + 2
    assert repo.get_explain_index(29) == rows[1]  # 넣은 그대로 읽힌다
    assert loader.load(repo.table, rows) == {"added": 0, "same": 2, "different": []}  # 다시 실행해도 안전
    changed = loader.rows({**INDEX, "entries": {"29": {**ENTRY, "chunks": {}}}})
    assert loader.load(repo.table, changed)["different"] == ["EXPLAIN#v1#29"] and scan() == after  # 덮어쓰지 않는다
    assert len(repo.list_profiles()) == 1 and repo.list_studies() == [] and repo.list_guild_configs() == []


@pytest.mark.parametrize("score,has_menu", [(40, True), (90, False)])
def test_failed_grade_has_menu_and_click_explains(monkeypatch, score, has_menu):
    from core.mission import today_kst
    monkeypatch.delenv("NOTION_TOKEN", raising=False)
    repo = HubRepoFake()
    monkeypatch.setattr(repo, "get_explain_index", lambda qid: ENTRY if qid == 29 else None, raising=False)
    uid = repo.ensure_user("42")
    repo.missions[(uid, today_kst())] = {"items": [
        {"type": "interview", "track": "cs_basic", "id": 29, "title": Q["title"], "status": "todo"}]}
    monkeypatch.setattr(h, "_get_deps", lambda: {"repo": repo})
    grade = {"score": score, "good": "", "missing": [], "model_answer": "", "followup": ""}
    out = h._run_interview_submit({"discord_id": "42", "options": {"track": "cs_basic", "answer": "가" * 40}},
                                  ask=ask(grade), edit=lambda *a: None)
    assert isinstance(out, dict) == has_menu
    if not has_menu:
        return
    menu = out["components"][0]["components"][0]
    assert menu["custom_id"] == "ex:42:29" and [o["value"] for o in menu["options"]] == \
        [str(i) for i in range(len(Q["key"]))]

    jobs, edited = [], []
    monkeypatch.setattr(h, "_invoke_async", lambda fn, p: jobs.append(p))
    monkeypatch.setattr(h, "_edit_original", lambda a, t, c: edited.append(c))
    monkeypatch.setattr("core.review.ask_ai", ask(GOOD))

    class Ctx:
        function_name = "f"

    def click(user):
        return json.loads(h.handler(_event({
            "type": 3, "application_id": "a", "token": "t", "member": {"user": {"id": user}},
            "data": {"custom_id": "ex:42:29", "values": ["1"]}}), Ctx())["body"])
    assert "본인" in click("99")["data"]["content"] and not jobs
    res = click("42")
    assert res["type"] == 5 and res["data"]["flags"] == 64
    h.handler(jobs[0], Ctx())
    assert GOOD["explanation"] in edited[0]["content"] and "MIT License" in edited[0]["content"]


# ── 정답과 적중률 ──
def _judge(**keys):
    return {"results": {k: {p: {"ok": True, "valid": {s: "인용" for s in v}} for p, v in
                            zip(("openai", "gemini"), gm)} for k, gm in keys.items()}}


def test_gold_uses_only_ai_judgements():
    gold = gold_ai.make_gold(_judge(a=("xy", "y"), b=("x", "z"), c=("", "")))
    assert gold["strict"] == {"a": ["y"], "b": [], "c": []}
    assert gold["broad"] == {"a": ["x", "y"], "b": ["x", "z"], "c": []}
    bad = _judge(a=("x", "x"))
    bad["results"]["a"]["gemini"]["ok"] = False
    with pytest.raises(ValueError):  # 빠진 판정을 채우지 않고 멈춘다
        gold_ai.make_gold(bad)


def test_review_removes_only_listed_sections_and_rejects_unreviewed():
    gold = {"strict": {"a": ["y"]}, "broad": {"a": ["x", "y"]}}
    out = gold_ai.apply_review(gold, {"removed": {"a": {"y": "이유"}}, "kept": {"a": ["x"]}})
    assert out == {"strict": {"a": []}, "broad": {"a": ["x"]}}
    with pytest.raises(ValueError):
        gold_ai.apply_review(gold, {"removed": {"a": {"y": "이유"}}, "kept": {}})


def test_score_excludes_keys_without_answer():
    hit = lambda *s: {"A": [{"sections": list(s)}]}  # noqa: E731
    s = gold_ai.score({"a": ["x"], "b": ["y"], "c": []}, {"top_k": 3, "keys": {"a": hit("w", "x"), "b": hit("w"),
                                                                              "c": hit("w")}}, "A")
    assert (s["hits"], s["total"], s["no_answer"]) == (1, 2, 1)
    assert s["missed_ids"] == ["b"] and s["no_answer_ids"] == ["c"]


def test_example_requests_stop_at_budget(monkeypatch):
    from core import review
    sent = []
    monkeypatch.setattr(review, "_openai_post", lambda *a, **k: sent.append(1) or {})
    monkeypatch.setattr(review, "_post", lambda *a, **k: sent.append(1) or {})
    examples.count_requests(Budget(2))
    review._openai_post()
    review._post()
    with pytest.raises(review.ReviewError):
        review._post()
    assert len(sent) == 2
