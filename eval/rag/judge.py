"""해설 검색 실험의 정답을 AI 두 개(GPT, Gemini)가 따로 고른다 (교차 판정).

    set -a; . ./.env; set +a
    python3 -m eval.rag.judge --dry-run     # 호출 없이 프롬프트 크기·예상 호출 수만
    python3 -m eval.rag.judge --yes         # 실제 호출 (최대 --max-calls 회, 재시도 포함)

- 두 AI는 서로의 답을 모른다. 후보는 섞인 순서의 전체 본문만 주고 검색 방식·순위·예상 정답은 주지 않는다.
- "핵심이 실제로 설명된 구역"만 고르고 본문에서 그대로 옮긴 근거 문장을 인용하게 한다.
  인용이 그 후보 본문에 없으면 그 선택은 무효다.
- 한쪽 AI가 실패해도 다른 AI로 대신하지 않는다 (그 핵심은 사람 확인으로 넘어감).
- HTTP 요청 하나하나를 호출로 센다. 내부 자동 재시도·대체 모델은 쓰지 않는다.
결과: eval/rag_data/judge.json (git 제외)
"""
import argparse
import json
import os
import re
import sys
import time
import urllib.error
from datetime import datetime

from core import review

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("RAG_DATA_DIR") or os.path.join(os.path.dirname(HERE), "rag_data")
PROVIDERS = ("openai", "gemini")
MIN_QUOTE = 8
TIMEOUT = 120.0
MAX_TRIES = 3  # (핵심, AI)마다 최초 1회 + 재시도 2회. 전체 상한(--max-calls)이 먼저다
RETRY_SLEEP = {"rate_limited": 20, "busy": 10, "timeout": 5, "network": 5, "bad_response": 2}
STOP_CODES = {"billing", "forbidden"}  # 결제·권한 문제는 고치지 않고 멈춘다

INSTRUCTIONS = """너는 면접 해설 자료의 정답을 표시하는 검토자다.
아래 [핵심]을 '실제로 설명하는' 후보 구역만 고른다.

고르는 기준
- 핵심의 주된 내용이 그 후보 본문에 직접 쓰여 있어야 한다.
- 주제가 비슷하거나 단어만 겹치는 구역은 고르지 않는다. (예: 핵심이 'TIME_WAIT의 역할'인데 본문은 TCP 연결 과정만 설명하면 고르지 않는다)
- 해당하는 구역이 없으면 빈 목록을 낸다. 억지로 고르지 않는다.
- 여러 구역이 설명하면 모두 고른다.

인용 규칙
- 고른 후보마다 그 핵심을 설명하는 문장을 그 후보 본문에서 한 글자도 바꾸지 말고 그대로 복사해 quote에 넣는다.
- 요약·번역·말줄임(…)·여러 곳 이어 붙이기를 하지 않는다. 본문에 없는 인용은 무효 처리된다.
- candidate에는 후보 번호(정수)를 넣는다."""


def build_prompt(item: dict) -> str:
    parts = [INSTRUCTIONS, "", f"[면접 질문] {item['question']}", f"[핵심] {item['key']}", "", "[후보]"]
    for j, c in enumerate(item["candidates"], 1):
        parts.append(f"\n<후보 {j}>\n제목: {c['title']}\n본문:\n{c['text']}\n</후보 {j}>")
    return "\n".join(parts)


OPENAI_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["selections"],
    "properties": {"selections": {"type": "array", "items": {
        "type": "object", "additionalProperties": False, "required": ["candidate", "quote"],
        "properties": {"candidate": {"type": "integer"}, "quote": {"type": "string"}}}}},
}
GEMINI_SCHEMA = {
    "type": "OBJECT", "required": ["selections"],
    "properties": {"selections": {"type": "ARRAY", "items": {
        "type": "OBJECT", "required": ["candidate", "quote"],
        "properties": {"candidate": {"type": "INTEGER"}, "quote": {"type": "STRING"}}}}},
}


def _norm(text: str) -> str:
    return " ".join(text.split())


def check_selections(item: dict, raw) -> dict:
    """AI가 낸 선택을 검사한다. 인용이 그 후보 본문에 그대로 있어야 유효."""
    valid, invalid = {}, []
    sels = raw.get("selections") if isinstance(raw, dict) else None
    if not isinstance(sels, list):
        return {"valid": {}, "invalid": [{"reason": "형식 오류"}]}
    n = len(item["candidates"])
    for s in sels:
        if not isinstance(s, dict):
            invalid.append({"reason": "형식 오류"})
            continue
        cand, quote = s.get("candidate"), s.get("quote")
        if not isinstance(cand, int) or not 1 <= cand <= n:
            invalid.append({"candidate": cand, "reason": "없는 후보 번호"})
            continue
        q = _norm(str(quote or "")).strip("\"'“”‘’ ")
        sid = item["candidates"][cand - 1]["section"]
        if len(q) < MIN_QUOTE:
            invalid.append({"section": sid, "quote": q, "reason": "인용이 너무 짧음"})
        elif q not in _norm(item["candidates"][cand - 1]["text"]):
            invalid.append({"section": sid, "quote": q, "reason": "인용이 본문에 없음"})
        elif sid not in valid:
            valid[sid] = q
    return {"valid": valid, "invalid": invalid}


class Budget:
    def __init__(self, limit: int):
        self.limit, self.used = limit, 0

    def take(self) -> bool:
        if self.used >= self.limit:
            return False
        self.used += 1
        return True


def _openai_once(prompt: str) -> dict:
    model = os.environ.get("OPENAI_MODEL") or review.OPENAI_DEFAULT_MODEL
    body = {"model": model, "messages": [{"role": "user", "content": prompt}],
            "response_format": {"type": "json_schema", "json_schema": {
                "name": "selections", "strict": True, "schema": OPENAI_SCHEMA}},
            "reasoning_effort": "low"}
    data = review._openai_post(body, os.environ["OPENAI_API_KEY"], TIMEOUT)
    return json.loads(data["choices"][0]["message"]["content"])


def _gemini_once(prompt: str) -> dict:
    model = os.environ.get("GEMINI_MODEL") or review.DEFAULT_MODEL
    config = {"responseMimeType": "application/json", "responseSchema": GEMINI_SCHEMA, "temperature": 0}
    if review.THINKING_LEVEL and review.THINKING_LEVEL != "off":
        config["thinkingConfig"] = {"thinkingLevel": review.THINKING_LEVEL}
    body = {"contents": [{"parts": [{"text": prompt}]}], "generationConfig": config}
    data = review._post(review.GEMINI_URL.format(model=model), os.environ["GEMINI_API_KEY"], body, TIMEOUT)
    return json.loads(data["candidates"][0]["content"]["parts"][0]["text"])


CALLERS = {"openai": _openai_once, "gemini": _gemini_once}


def _error_code(e: Exception) -> str:
    if isinstance(e, urllib.error.HTTPError):
        detail = ""
        try:
            detail = e.read().decode(errors="replace")[:300]
        except Exception:
            pass
        if e.code == 429:
            return "billing" if "insufficient_quota" in detail else "rate_limited"
        return {401: "forbidden", 402: "billing", 403: "forbidden", 500: "busy", 503: "busy"}.get(e.code, f"http_{e.code}")
    if isinstance(e, (TimeoutError,)) or "timed out" in repr(e).lower():
        return "timeout"
    if isinstance(e, urllib.error.URLError):
        return "network"
    if isinstance(e, (KeyError, IndexError, TypeError, ValueError)):
        return "bad_response"
    return type(e).__name__


def judge_one(provider: str, item: dict, budget: Budget, call=None, sleep=time.sleep, log=print) -> dict:
    """한 AI가 한 핵심을 판정. 실패해도 다른 AI로 넘기지 않는다."""
    call = call or CALLERS[provider]
    prompt = build_prompt(item)
    errors = []
    for attempt in range(MAX_TRIES):
        if not budget.take():
            errors.append("budget_exhausted")
            break
        started = time.monotonic()
        try:
            raw = call(prompt)
        except Exception as e:  # noqa: BLE001 - 오류 종류만 기록
            code = _error_code(e)
            errors.append(code)
            log(json.dumps({"key": item["id"], "provider": provider, "attempt": attempt + 1, "error": code,
                            "calls": budget.used}, ensure_ascii=False))
            if code in STOP_CODES:
                raise SystemExit(f"{provider}: {code} — 결제·권한 문제라 멈춥니다.")
            if attempt + 1 < MAX_TRIES:
                sleep(RETRY_SLEEP.get(code, 5))
            continue
        checked = check_selections(item, raw)
        log(json.dumps({"key": item["id"], "provider": provider, "attempt": attempt + 1,
                        "seconds": round(time.monotonic() - started, 1), "calls": budget.used},
                       ensure_ascii=False))  # 선택 내용은 화면에 내지 않는다
        return {"ok": True, "attempts": attempt + 1, "errors": errors, **checked}
    return {"ok": False, "attempts": len([e for e in errors if e != "budget_exhausted"]), "errors": errors,
            "valid": {}, "invalid": []}


def agreement(results: dict, items: list) -> dict:
    """핵심 단위 완전 일치와 후보 단위 일치(코헨 카파)."""
    both_ok = [it for it in items if all(results[it["id"]][p]["ok"] for p in PROVIDERS)]
    exact = [it["id"] for it in both_ok
             if set(results[it["id"]]["openai"]["valid"]) == set(results[it["id"]]["gemini"]["valid"])]
    a = b = c = d = 0  # 후보 단위: 둘 다 고름 / GPT만 / Gemini만 / 둘 다 안 고름
    for it in both_ok:
        g, m = set(results[it["id"]]["openai"]["valid"]), set(results[it["id"]]["gemini"]["valid"])
        for cand in it["candidates"]:
            sid = cand["section"]
            a += sid in g and sid in m
            b += sid in g and sid not in m
            c += sid not in g and sid in m
            d += sid not in g and sid not in m
    n = a + b + c + d
    po = (a + d) / n if n else 0.0
    pe = (((a + b) * (a + c)) + ((c + d) * (b + d))) / (n * n) if n else 0.0
    kappa = (po - pe) / (1 - pe) if n and pe < 1 else None
    return {"keys_total": len(items), "keys_both_ok": len(both_ok), "keys_exact_agree": len(exact),
            "exact_agree_ids": exact, "candidates": n, "both_yes": a, "openai_only": b, "gemini_only": c,
            "both_no": d, "candidate_agreement": round(po, 4), "kappa": None if kappa is None else round(kappa, 4)}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--yes", action="store_true", help="유료 호출 확인")
    ap.add_argument("--max-calls", type=int, default=60)
    args = ap.parse_args(argv)
    with open(os.path.join(DATA, "candidates.json"), encoding="utf-8") as f:
        items = json.load(f)["keys"]
    planned = len(items) * len(PROVIDERS)
    sizes = [len(build_prompt(it)) for it in items]
    print(f"핵심 {len(items)}개 × AI {len(PROVIDERS)}개 = 기본 {planned}회, 재시도 포함 상한 {args.max_calls}회")
    print(f"프롬프트 글자 수: 최소 {min(sizes)} · 중앙 {sorted(sizes)[len(sizes)//2]} · 최대 {max(sizes)}")
    if args.dry_run:
        return 0
    if not args.yes:
        print("실제 호출은 --yes 를 붙여 실행하세요.")
        return 1
    missing = [k for k in ("OPENAI_API_KEY", "GEMINI_API_KEY") if not os.environ.get(k)]
    if missing:
        print("환경변수가 없습니다: " + ", ".join(missing))
        return 1
    budget = Budget(args.max_calls)
    out_path = os.path.join(DATA, "judge.json")
    results = {}
    # 한 핵심을 두 AI에 차례로 묻되, 서로의 결과는 프롬프트에 넣지 않는다
    for it in items:
        results[it["id"]] = {p: judge_one(p, it, budget) for p in PROVIDERS}
    out = {"created_at": datetime.now().isoformat(timespec="seconds"),
           "models": {"openai": os.environ.get("OPENAI_MODEL") or review.OPENAI_DEFAULT_MODEL,
                      "gemini": os.environ.get("GEMINI_MODEL") or review.DEFAULT_MODEL},
           "calls_used": budget.used, "max_calls": args.max_calls, "results": results,
           "agreement": agreement(results, items)}
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    ag = out["agreement"]
    inv = {p: sum(len(results[k][p]["invalid"]) for k in results) for p in PROVIDERS}
    val = {p: sum(len(results[k][p]["valid"]) for k in results) for p in PROVIDERS}
    fail = {p: sum(not results[k][p]["ok"] for k in results) for p in PROVIDERS}
    print(f"\n호출 {budget.used}/{args.max_calls}회 · 실패한 판정 {fail}")
    print(f"유효 선택 {val} · 인용 무효로 뺀 선택 {inv}")
    print(f"핵심 단위 완전 일치 {ag['keys_exact_agree']}/{ag['keys_both_ok']} (둘 다 성공한 핵심 기준) · "
          f"후보 단위 일치율 {ag['candidate_agreement']} · 카파 {ag['kappa']}")
    print(f"저장: {os.path.relpath(out_path)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
