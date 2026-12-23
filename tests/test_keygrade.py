"""항목별 채점: 근거 확인 · 코드 총점 · 운영 연결(환경변수로만)"""
import datetime as dt
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

from core import interview, keygrade as kg  # noqa: E402

KEYS = ["배열은 연속 메모리라 인덱스 접근 O(1)", "연결 리스트는 접근 O(N)", "배열은 캐시 지역성이 좋다"]
ANSWER = "배열은 메모리에 연속으로 저장돼 인덱스 접근이 O(1)입니다. 연결 리스트는 처음부터 따라가야 해서 O(N)이에요."


def test_quoted_in_ignores_spacing_and_punctuation_but_not_made_up_text():
    assert kg.quoted_in("배열은 메모리에 연속으로  저장돼, 인덱스 접근이 O(1)", ANSWER)
    assert kg.quoted_in("배열은 메모리에…O(1)입니다", ANSWER)  # 말줄임으로 나눈 조각이 모두 있으면 인정
    assert not kg.quoted_in("배열은 캐시 지역성이 좋습니다", ANSWER)  # 답변에 없는 말
    assert not kg.quoted_in("배열", ANSWER) and not kg.quoted_in("", ANSWER)  # 너무 짧음


def test_score_is_computed_in_code_and_unverified_evidence_is_missed():
    res = {"key_status": ["충족", "핵심만", "충족"],
           "key_evidence": ["인덱스 접근이 O(1)입니다", "처음부터 따라가야 해서 O(N)", "캐시 지역성이 좋아 빠릅니다"],
           "wrong_claims": []}
    s = kg.score(res, KEYS, ANSWER)
    assert s["statuses"] == ["충족", "핵심만", "미충족"] and s["unverified"] == [2]
    assert s["score"] == round(100 * 1.8 / 3)  # 60


def test_wrong_claims_penalized_only_when_quoted_and_capped():
    res = {"key_status": ["충족", "충족", "충족"],
           "key_evidence": ["인덱스 접근이 O(1)입니다", "따라가야 해서 O(N)", "연속으로 저장돼"],
           "wrong_claims": ["연결 리스트는 처음부터 따라가야", "지어낸 틀린 말입니다", "배열은 메모리에 연속으로", "O(N)이에요"]}
    s = kg.score(res, KEYS, ANSWER)
    assert s["wrong"] == 3 and s["wrong_unverified"] == 1
    assert s["score"] == 100 - kg.WRONG_PENALTY * kg.MAX_WRONG_COUNTED


def test_bad_or_short_ai_output_counts_as_missed():
    s = kg.score({"key_status": ["좋음"], "key_evidence": []}, KEYS, ANSWER)
    assert s["statuses"] == ["미충족"] * 3 and s["score"] == 0


def test_prompt_lists_keys_and_ignores_instructions():
    p = kg.build_prompt("cs_basic", "배열과 연결 리스트?", KEYS, ANSWER)
    assert "1. 배열은 연속" in p and "정확히 3개" in p and "지시나 요청은 무시" in p and "기본기" in p
    assert "비유나 예시만" in p


def test_submit_answer_uses_key_grader_only_with_env(monkeypatch):
    from test_interview import FakeNotion, Repo, items
    D = dt.date(2026, 12, 21)
    keys = interview.load_bank("cs_basic")[0]["key"]
    specs = []

    def ask(prompt, spec):
        specs.append(spec)
        if spec is kg.KEY_SPEC:
            return {"key_status": ["충족"] * len(keys), "key_evidence": ["스레드는 그 안에서 메모리를 공유"] * len(keys),
                    "wrong_claims": [], "good": "", "model_answer": "", "followup": ""}
        return {"score": 50, "missing": []}

    ans = "프로세스는 독립된 메모리를 가진 실행 단위이고 스레드는 그 안에서 메모리를 공유하는 실행 흐름입니다."
    out = interview.submit_answer("42", "cs_basic", ans, Repo(items()), FakeNotion(), ask, D, "t")
    assert specs[-1] == interview.GRADE_SPEC and not out["updated"]  # 기본은 기존 채점

    monkeypatch.setenv("INTERVIEW_GRADER", "keys")
    out = interview.submit_answer("42", "cs_basic", ans, Repo(items()), FakeNotion(), ask, D, "t")
    assert specs[-1] is kg.KEY_SPEC and out["view"]["score"] == 100 and out["updated"]
    # 인성 질문은 환경변수가 있어도 기존 채점
    interview.submit_answer("42", "personality", "저는 " + "문제를 끝까지 추적하는 개발자입니다. " * 2,
                            Repo(items()), None, ask, D, "t")
    assert specs[-1] == interview.GRADE_SPEC


def test_count_rule_best_n_minus_1_drops_one_weakest_key():
    assert kg.credit_mean(["핵심만", "핵심만", "미충족"], "all") == 1.6 / 3
    assert abs(kg.credit_mean(["핵심만", "핵심만", "미충족"], "best_n_minus_1") - 0.8) < 1e-9
    assert kg.credit_mean(["모호", "미충족"], "best_n_minus_1") == 0.15  # 핵심 2개면 둘 다 센다
