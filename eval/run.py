"""현재 면접 채점기를 데이터셋으로 측정한다. 운영과 같은 함수(reference_for → build_grade_prompt →
review.ask_ai → grade_view)를 그대로 부른다.

    python -m eval.run --split dev                 # 호출 수만 보여 주고 끝 (돈 안 듦)
    python -m eval.run --split dev --yes           # 실제 측정 → eval/results/ 에 기록
    python -m eval.run --split dev --yes --save-baseline   # 기준값 eval/baselines/dev.json
    python -m eval.run --split test --final --yes --save-baseline  # test는 최종 확인 때만

필요한 환경변수: OPENAI_API_KEY / GEMINI_API_KEY (있는 것만 씀, 순서는 AI_PROVIDERS),
cs_advanced 질문이 있으면 NOTION_TOKEN 과 NOTION_CS_DB_ID. 운영과 같은 모델로 재려면
OPENAI_MODEL · GEMINI_MODEL · GEMINI_FALLBACK_MODEL · AI_PROVIDERS 도 운영 값으로 맞춘다.
"""

import argparse
import datetime as dt
import hashlib
import json
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core import interview, review  # noqa: E402
from eval import keygrade  # noqa: E402
from eval import dataset as ds  # noqa: E402
from eval.metrics import summarize  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
RESULTS_DIR = os.path.join(HERE, "results")      # git 제외 (호출별 기록)
BASELINE_DIR = os.path.join(HERE, "baselines")   # 기준값 (답변 원문 없음)
GRADER = "v1-holistic"  # 지금 운영 채점기: 프롬프트에서 AI가 총점을 직접 매김
GRADERS = {"v1": GRADER, "v2": keygrade.PROMPT_VERSION}  # v2: 항목별 판정 + 코드 계산 (eval/keygrade.py, 실험용)
JOB_LABEL = "백엔드 개발자"


class Questions:
    """question id -> 미션 항목(dict). cs_advanced는 노션에서 한 번만 읽는다"""

    def __init__(self, notion=None):
        self.notion = notion
        self._basic = {q["id"]: q for q in interview.load_bank("cs_basic")}
        self._adv = None

    def item(self, qid: str) -> dict:
        track, num = ds.parse_question(qid)
        if track == "cs_basic":
            q = self._basic.get(num)
            if not q:
                raise ds.DatasetError(f"cs_basic에 {num}번 질문이 없음")
            return {"track": track, "id": num, "title": q["title"], "category": q.get("category", "")}
        if self._adv is None:
            db = os.environ.get("NOTION_CS_DB_ID")
            if not (self.notion and db):
                raise ds.DatasetError("cs_advanced 질문은 NOTION_TOKEN 과 NOTION_CS_DB_ID 가 필요")
            self._adv = {q["id"]: q for q in interview.load_notion_questions(self.notion, db)}
        q = self._adv.get(num)
        if not q:
            raise ds.DatasetError(f"노션 CS 질문 DB에 {num}번이 없음")
        return {"track": track, "id": num, "title": q["title"], "pageId": q["pageId"]}

    def key_count(self, qid: str) -> int | None:
        track, num = ds.parse_question(qid)
        return len(self._basic[num].get("key") or []) if track == "cs_basic" and num in self._basic else None


class Task:
    """답변 하나를 채점하는 데 필요한 것: 프롬프트, 응답 형식, 응답 → grade_view 입력 변환"""

    def __init__(self, item, prompt, spec, post=None):
        self.item, self.prompt, self.spec, self.post = item, prompt, spec, post or (lambda r: r)


def prepare(rows: list[dict], questions: Questions, grader: str = "v1") -> dict:
    """답변마다 프롬프트를 미리 만든다 (노션 조회는 채점 시간에 넣지 않음)"""
    refs, tasks = {}, {}
    for r in rows:
        if r["question"] not in refs:
            item = questions.item(r["question"])
            refs[r["question"]] = (item, *interview.reference_for(item, questions.notion))
        item, reference, followups = refs[r["question"]]
        answer = r["answer"][:2000]
        if grader == "v2":
            tasks[r["id"]] = Task(item, keygrade.build_prompt(item["track"], item["title"], reference, answer),
                                  keygrade.KEY_SPEC,
                                  lambda res, k=reference, a=answer: keygrade.to_grade_result(res, k, a))
        else:
            tasks[r["id"]] = Task(item, interview.build_grade_prompt(item["track"], item["title"], reference,
                                                                     answer, followups, JOB_LABEL),
                                  interview.GRADE_SPEC)
    return tasks


RATE_LIMIT_WAITS = (10, 20, 40)  # 모든 AI가 호출 한도에 걸리면 이만큼 쉬고 같은 답변을 다시 채점


def grade_calls(rows: list[dict], tasks: dict, ask, repeats: int, log=print, sleep=None) -> list[dict]:
    """답변마다 repeats번 채점. 답변 원문·AI 피드백은 기록하지 않는다"""
    calls = []
    for run in range(repeats):  # 같은 답변을 연달아 부르지 않도록 바깥 반복을 회차로
        for r in rows:
            task = tasks[r["id"]]
            item = task.item
            waits = list(RATE_LIMIT_WAITS)
            while True:
                used = {}
                started = time.monotonic()
                result, error = None, None
                try:
                    result = ask(task.prompt, spec=task.spec, used=used)
                    if isinstance(result, dict):
                        result = task.post(result)
                except review.ReviewError as e:
                    error = e.code
                except Exception as e:  # 운영(submit_answer)도 모든 예외를 '채점 실패'로 처리한다
                    error = type(e).__name__
                seconds = time.monotonic() - started
                if error != "rate_limited" or not waits:
                    break
                wait = waits.pop(0)
                log(f"  {r['id']} 호출 한도 → {wait}초 뒤 다시")
                (sleep or time.sleep)(wait)
            view = interview.grade_view(item["track"], item["title"], result if isinstance(result, dict) else None)
            keys = (result or {}).get("_keys") if isinstance(result, dict) else None
            calls.append({"row": r["id"], "run": run, "score": view["score"],
                          **({"keys": {k: keys[k] for k in ("raw_statuses", "statuses", "unverified", "wrong",
                                                            "wrong_unverified")}} if keys else {}),
                          "passed": view["passed"] if view["score"] is not None else None,
                          "seconds": round(seconds, 3), "error": error, "provider": used.get("provider"),
                          "fallback_from": used.get("failed") or []})
            # 답변별 점수는 화면에 내지 않는다 (사람 채점이 AI 점수에 끌려가지 않게). 파일에만 남긴다
            log(f"  [{run + 1}/{repeats}] {r['id']} {'채점됨' if view['score'] is not None else '실패: ' + str(error)}"
                f" ({seconds:.1f}s, {used.get('provider') or '-'}"
                f"{', 앞선 실패 ' + ','.join(used['failed']) if used.get('failed') else ''})")
    return calls


def recording_ask(prompt: str, spec: dict, used: dict) -> dict:
    """review.ask_ai를 그대로 부르되, 어떤 AI가 답했는지 used에 적는다 (운영 코드는 건드리지 않음)"""
    original = dict(review.PROVIDERS)
    try:
        for name, (env, fn) in original.items():
            def wrapped(*a, _fn=fn, _name=name, **kw):
                used["provider"] = _name
                used["tries"] = used.get("tries", 0) + 1
                try:
                    return _fn(*a, **kw)
                except review.ReviewError as e:  # 대체 AI로 넘어간 이유 (오류 코드만, 응답 원문은 남기지 않음)
                    used.setdefault("failed", []).append(f"{_name}:{e.code}")
                    raise
            review.PROVIDERS[name] = (env, wrapped)
        return review.ask_ai(prompt, spec=spec)
    finally:
        review.PROVIDERS.clear()
        review.PROVIDERS.update(original)


def answer_sha(answer: str) -> str:
    """측정 뒤 답변이 바뀌었는지 확인용 (원문 대신 해시만 남김)"""
    return hashlib.sha256(answer.encode("utf-8")).hexdigest()[:16]


def per_row(calls: list[dict], rows: list[dict]) -> dict:
    """답변별 점수·합격 여부 (회차 순서대로)"""
    out = {r["id"]: {"question": r["question"], "answer_sha": answer_sha(r["answer"]),
                     "scores": [], "passed": [], "errors": 0} for r in rows}
    for c in calls:
        pr = out[c["row"]]
        if c["score"] is None:
            pr["errors"] += 1
        else:
            pr["scores"].append(c["score"])
            pr["passed"].append(c["passed"])
    return out


def environment() -> dict:
    keys = ("AI_PROVIDERS", "OPENAI_MODEL", "GEMINI_MODEL", "GEMINI_FALLBACK_MODEL", "GEMINI_THINKING",
            "AI_DEADLINE_SECONDS", "INTERVIEW_PASS_SCORE")
    env = {k: os.environ.get(k) for k in keys}
    env["providers_available"] = review.available_providers()
    env["defaults"] = {"openai_model": review.OPENAI_DEFAULT_MODEL, "gemini_model": review.DEFAULT_MODEL,
                       "gemini_fallback": review.FALLBACK_MODEL, "pass_score": interview.PASS_SCORE,
                       "deadline_seconds": review.AI_DEADLINE}
    env["keygrade"] = {"prompt": keygrade.PROMPT_VERSION, "credit": keygrade.CREDIT, "count_rule": keygrade.COUNT_RULE,
                       "wrong_penalty": keygrade.WRONG_PENALTY, "max_wrong_counted": keygrade.MAX_WRONG_COUNTED}
    return env


def git_commit() -> str | None:
    try:
        out = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, cwd=ROOT)
        dirty = subprocess.run(["git", "status", "--porcelain", "--", "core"], capture_output=True, text=True,
                               cwd=ROOT).stdout.strip()
        return out.stdout.strip() + ("-dirty" if dirty else "") if out.returncode == 0 else None
    except OSError:
        return None


def main(argv=None, ask=None, notion=None, log=print) -> dict | None:
    p = argparse.ArgumentParser(description="면접 채점기 평가")
    p.add_argument("--split", choices=ds.SPLITS, required=True)
    p.add_argument("--repeats", type=int, default=5, help="같은 답변을 채점할 횟수 (점수 편차용)")
    p.add_argument("--limit", type=int, help="앞에서부터 이 개수의 답변만 (빠른 점검용)")
    p.add_argument("--data", default=ds.DEFAULT_PATH)
    p.add_argument("--yes", action="store_true", help="유료 AI 호출을 실제로 한다")
    p.add_argument("--final", action="store_true", help="test split은 최종 확인 때만 이 옵션으로")
    p.add_argument("--save-baseline", action="store_true")
    p.add_argument("--overwrite", action="store_true", help="이미 있는 기준값을 덮어쓴다")
    p.add_argument("--grader", choices=sorted(GRADERS), default="v1", help="v1: 지금 운영, v2: 항목별 채점")
    p.add_argument("--tag", default="", help="결과 파일 이름에 붙일 표시 (예: try1)")
    a = p.parse_args(argv)

    if a.split == "test" and not a.final:
        p.error("test split은 최종 확인용이다. 조정·비교는 dev로 하고, 최종 확인일 때만 --final 을 붙인다")
    if a.repeats < 1:
        p.error("--repeats는 1 이상")

    if notion is None and os.environ.get("NOTION_TOKEN"):
        from core.notion import NotionClient
        notion = NotionClient()
    questions = Questions(notion)
    rows = ds.load(a.data)
    ds.validate(rows, {r["question"]: questions.key_count(r["question"]) for r in rows
                       if questions.key_count(r["question"])})
    rows = [r for r in rows if r["split"] == a.split][: a.limit]
    if not rows:
        p.error(f"{a.split} split에 답변이 없음")
    unlabeled = [r["id"] for r in rows if not ds.labeled(r)]
    suffix = "" if a.grader == "v1" else f"-{a.grader}"
    baseline_path = os.path.join(BASELINE_DIR, f"{a.split}{suffix}.json")
    if a.save_baseline:
        if unlabeled:
            p.error(f"사람 합격 판정이 빈 답변이 있어 기준값을 저장할 수 없음: {unlabeled[:10]}")
        if a.limit:
            p.error("--limit 로 일부만 잰 결과는 기준값으로 저장하지 않는다")
        if os.path.exists(baseline_path) and not a.overwrite:
            p.error(f"{baseline_path} 가 이미 있음. 덮어쓰려면 --overwrite")

    n_calls = len(rows) * a.repeats
    log(f"[계획] {a.split} 답변 {len(rows)}개 × {a.repeats}회 = AI 채점 호출 {n_calls}번 "
        f"(실패 시 대체 AI 호출이 더해질 수 있음). AI 순서: {review.available_providers() or '키 없음'}")
    if unlabeled:
        log(f"[주의] 사람 합격 판정이 빈 답변 {len(unlabeled)}개는 일치율에서 빠진다")
    if not a.yes:
        log("실제로 호출하려면 --yes 를 붙인다.")
        return None
    if ask is None and not review.available_providers():
        p.error("OPENAI_API_KEY 또는 GEMINI_API_KEY 환경변수가 필요")

    tasks = prepare(rows, questions, a.grader)
    calls = grade_calls(rows, tasks, ask or recording_ask, a.repeats, log)
    human = {r["id"]: r["human_pass"] for r in rows}
    summary = {"grader": GRADERS[a.grader], "tag": a.tag, "split": a.split, "repeats": a.repeats, "limit": a.limit, "commit": git_commit(),
               "created": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
               "environment": environment(), "metrics": summarize(calls, human)}

    os.makedirs(RESULTS_DIR, exist_ok=True)
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    name = "-".join(x for x in (stamp, a.grader if a.grader != "v1" else "", a.tag, a.split) if x)
    out = os.path.join(RESULTS_DIR, f"{name}.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump({**summary, "rows": per_row(calls, rows), "calls": calls}, f, ensure_ascii=False, indent=1)
    log(json.dumps(summary["metrics"], ensure_ascii=False, indent=1))  # 전체 지표만 (답변별 점수 없음)
    log(f"호출별 기록: {out}")

    if a.save_baseline:
        write_baseline(baseline_path, summary, calls, human)
        log(f"기준값 저장: {baseline_path}")
    return summary


def write_baseline(path: str, summary: dict, calls: list[dict], human: dict) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    rows = {}
    for c in calls:
        pr = rows.setdefault(c["row"], {"human_pass": human[c["row"]], "scores": [], "errors": 0})
        if c["score"] is None:
            pr["errors"] += 1
        else:
            pr["scores"].append(c["score"])
    with open(path, "w", encoding="utf-8") as f:
        json.dump({**summary, "rows": rows}, f, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
