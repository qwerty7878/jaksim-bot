"""AI 코드 리뷰 (백준허브로 올라온 풀이 코드). 채널과 무관한 로직.

이미 '맞았습니다'를 받은 코드라 정답 여부 대신
복잡도 / 다른 풀이 / 코드 개선 / 면접 질문 을 짧게 돌려준다.
"""

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

from core.tiers import level_to_korean

CODE_EXTS = (".py", ".java", ".cc", ".cpp", ".c", ".js", ".ts", ".kt", ".swift", ".go", ".rs", ".rb", ".cs", ".sql")
MAX_CODE_CHARS = 8000
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
DEFAULT_MODEL = "gemini-flash-lite-latest"  # 모델은 GEMINI_MODEL 환경변수로 바꿀 수 있다
# 기본 모델이 붐비거나 느리면 이 모델로 한 번 더 시도한다
FALLBACK_MODEL = os.environ.get("GEMINI_FALLBACK_MODEL", "gemini-flash-latest")


# 한 번의 AI 요청(여러 모델·재시도 포함)에 쓰는 총 시간. Lambda 제한 90초 안에서
# 노션 조회(최대 ~16초)와 디스코드 전송(최대 ~20초)까지 끝나도록 잡는다.
AI_DEADLINE = float(os.environ.get("AI_DEADLINE_SECONDS", "45"))
MIN_ATTEMPT_SECONDS = 3.0  # 남은 시간이 이보다 적으면 새로 시도하지 않는다
# GPT가 마감을 다 쓰면 Gemini가 시도조차 못 한다 → GPT 한 번에 기다리는 상한 (남은 ~20초는 Gemini 몫)
OPENAI_TIMEOUT = float(os.environ.get("OPENAI_TIMEOUT_SECONDS", "25"))


def _budget(timeout: float, deadline_at: float | None) -> float:
    """이번 시도에 쓸 타임아웃: 원래 값과 남은 시간 중 작은 것. 시간이 없으면 timeout 오류"""
    if deadline_at is None:
        return timeout
    left = deadline_at - time.monotonic()
    if left < MIN_ATTEMPT_SECONDS:
        raise ReviewError("timeout", f"deadline ({left:.1f}s left)")
    return min(timeout, left)


class ReviewError(Exception):
    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code}: {detail}")
        self.code, self.detail = code, detail


def solution_paths(paths: list[str], source: str, problem_id: int) -> list[str]:
    """커밋 경로 중 해당 문제의 풀이 코드 파일만 (README, 입출력 예제 제외)"""
    folder = {"boj": "백준", "programmers": "프로그래머스"}[source]
    out = []
    for p in paths:
        parts = p.split("/")
        if len(parts) >= 4 and parts[0] == folder and parts[2].split(".")[0] == str(problem_id):
            if p.lower().endswith(CODE_EXTS):
                out.append(p)
    return out


def fetch_code(repo: str, sha: str, path: str, timeout: float = 5.0) -> str:
    url = f"https://raw.githubusercontent.com/{repo}/{sha}/{urllib.parse.quote(path)}"
    req = urllib.request.Request(url, headers={"User-Agent": "daily-study-bot"})
    with urllib.request.urlopen(req, timeout=timeout) as res:
        return res.read().decode("utf-8", errors="replace")[:MAX_CODE_CHARS]


RUBRIC = [  # (키, 이름, 만점)
    ("efficiency", "효율", 40),
    ("readability", "가독성", 30),
    ("quality", "코드 품질", 20),
    ("robustness", "견고성", 10),
]
PASS_SCORE = 90  # 이 점수 이상이면 개선 코드를 만들지 않는다

SCHEMA = {
    "type": "OBJECT",
    "properties": {
        **{f"score_{k}": {"type": "INTEGER"} for k, _, _ in RUBRIC},
        "complexity": {"type": "STRING"},
        "alternative": {"type": "STRING"},
        "improvements": {"type": "ARRAY", "items": {"type": "STRING"}},
        "interview_question": {"type": "STRING"},
        "improved_code": {"type": "STRING"},
    },
    "required": [f"score_{k}" for k, _, _ in RUBRIC]
    + ["complexity", "alternative", "improvements", "interview_question", "improved_code"],
}


def build_prompt(title: str, problem_id: int, level: int | None, language: str, code: str) -> str:
    tier = f" ({level_to_korean(level)})" if level else ""
    rubric = "\n".join(f"  - score_{k}: {name} (0~{full}점)" for k, name, full in RUBRIC)
    return f"""너는 취업 준비생의 알고리즘 풀이를 봐 주는 시니어 개발자다.
아래 코드는 백준 {problem_id}번 「{title}」{tier}을 이미 '맞았습니다'로 통과한 {language} 풀이다.
정답 여부는 말하지 말고 한국어로 답하라.

[채점] 100점 만점, 항목별 점수는 정수로. 기준은 엄격하게, 대부분의 풀이가 60~90점에 오도록.
{rubric}
  효율: 제한 안에서 최적 복잡도인지 / 가독성: 이름·구조·흐름이 읽기 쉬운지
  코드 품질: 중복·불필요한 연산·언어다운 문법 / 견고성: 경계값·입력 처리

[리뷰] 각 항목은 한 문장, 100자 이내.
- complexity: 시간·공간 복잡도와 최적인지 한마디
- alternative: 다른 접근이나 더 나은 풀이의 핵심 아이디어 (없으면 이 풀이가 좋은 이유)
  다른 풀이를 제안할 때는 작은 반례(예: 길이 2~4 입력)를 스스로 대입해 틀리지 않는지 확인하라.
  조금이라도 확실하지 않으면 다른 풀이를 제안하지 말고, 이 풀이가 좋은 이유를 써라.
- improvements: 구체적인 개선점 최대 3개. 없으면 빈 배열
- interview_question: 이 풀이를 두고 면접관이 물어볼 만한 질문 1개

[개선 코드] 총점이 {PASS_SCORE}점 미만일 때만 improved_code에 같은 언어로 제출 가능한 전체 코드를 쓴다.
원래 코드의 풀이 로직(알고리즘, 처리 순서, 결과)은 절대 바꾸지 말고 가독성과 코드 품질만 다듬어라.
improvements도 같은 원칙: 정답 로직을 바꾸는 제안은 하지 말 것.
바꾼 줄에는 짧은 한국어 주석을 단다. 총점이 {PASS_SCORE}점 이상이면 improved_code는 빈 문자열.

코드:
```
{code}
```"""


# 요즘 Flash 모델은 답하기 전에 '생각' 단계를 길게 거쳐 느릴 수 있다. 짧은 리뷰라 낮게 둔다.
THINKING_LEVEL = os.environ.get("GEMINI_THINKING", "low")


def _post(url: str, api_key: str, body: dict, timeout: float) -> dict:
    req = urllib.request.Request(
        url, data=json.dumps(body).encode(), method="POST",
        headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
    )
    with urllib.request.urlopen(req, timeout=timeout) as res:
        return json.loads(res.read())


def gemini_schema(spec: dict) -> dict:
    """{"score": "integer", "missing": "array", ...} -> Gemini responseSchema"""
    t = {"integer": {"type": "INTEGER"}, "string": {"type": "STRING"},
         "array": {"type": "ARRAY", "items": {"type": "STRING"}}}
    return {"type": "OBJECT", "properties": {k: t[v] for k, v in spec.items()}, "required": list(spec)}


def openai_schema(spec: dict) -> dict:
    t = {"integer": {"type": "integer"}, "string": {"type": "string"},
         "array": {"type": "array", "items": {"type": "string"}}}
    return {"type": "object", "properties": {k: t[v] for k, v in spec.items()}, "required": list(spec),
            "additionalProperties": False}


def _ask_once(prompt: str, api_key: str, model: str, timeout: float, schema: dict | None = None,
              deadline_at: float | None = None) -> dict:
    url = GEMINI_URL.format(model=model)
    config = {"responseMimeType": "application/json", "responseSchema": schema or SCHEMA, "temperature": 0.3}
    body = {"contents": [{"parts": [{"text": prompt}]}], "generationConfig": config}
    if THINKING_LEVEL and THINKING_LEVEL != "off":
        config["thinkingConfig"] = {"thinkingLevel": THINKING_LEVEL}
    started = time.monotonic()
    try:
        return _post(url, api_key, body, _budget(timeout, deadline_at))
    except urllib.error.HTTPError as e:
        # 모델이 thinkingLevel을 모르면 400 -> 생각 설정 없이 한 번 더
        if e.code == 400 and "thinkingConfig" in config:
            config.pop("thinkingConfig")
            return _post(url, api_key, body,
                         _budget(max(5.0, timeout - (time.monotonic() - started)), deadline_at))
        raise


def ask_gemini(prompt: str, api_key: str | None = None, model: str | None = None, timeout: float = 30.0,
               sleep=time.sleep, spec: dict | None = None, deadline_at: float | None = None) -> dict:
    """deadline_at: time.monotonic() 기준 마감 시각. 재시도·대체 모델까지 이 시각을 넘기지 않는다"""
    api_key = api_key or os.environ["GEMINI_API_KEY"]
    model = model or os.environ.get("GEMINI_MODEL") or DEFAULT_MODEL
    # 붐빌 때(500/503): 같은 모델 한 번 더 -> 가벼운 모델로 한 번 더
    attempts = [model, model] + ([FALLBACK_MODEL] if FALLBACK_MODEL and FALLBACK_MODEL != model else [])
    started = time.monotonic()
    for i, m in enumerate(attempts):
        try:
            data = _ask_once(prompt, api_key, m, timeout, gemini_schema(spec) if spec else None, deadline_at)
            break
        except urllib.error.HTTPError as e:
            detail = e.read().decode(errors="replace")[:300]
            print(json.dumps({"level": "warn", "gemini": e.code, "model": m, "body": detail}, ensure_ascii=False))
            if e.code in (500, 503) and i + 1 < len(attempts):
                sleep(2)
                continue
            code = {429: "rate_limited", 402: "billing", 403: "forbidden", 503: "busy", 500: "busy"}.get(
                e.code, f"http_{e.code}")
            raise ReviewError(code, detail)
        except (urllib.error.URLError, TimeoutError) as e:
            print(json.dumps({"level": "warn", "gemini": "network", "model": m,
                              "seconds": round(time.monotonic() - started, 1), "error": repr(e)}, ensure_ascii=False))
            timed_out = isinstance(e, TimeoutError) or "timed out" in repr(e).lower()
            # 느리면 같은 모델을 또 기다리지 않고 다른 모델로 넘어간다
            nxt = next((x for x in attempts[i + 1:] if x != m), None)
            if timed_out and nxt and time.monotonic() - started < 40:
                attempts[i + 1:] = [nxt]
                continue
            raise ReviewError("timeout" if timed_out else "network", repr(e))
    try:
        text = data["candidates"][0]["content"]["parts"][0]["text"]
        return json.loads(text)
    except (KeyError, IndexError, ValueError) as e:
        raise ReviewError("bad_response", repr(e))


# ── OpenAI (GPT) ──
OPENAI_URL = "https://api.openai.com/v1/chat/completions"
OPENAI_DEFAULT_MODEL = "gpt-6-luna"  # 가장 저렴한 축. OPENAI_MODEL 환경변수로 바꿀 수 있다

OPENAI_SCHEMA = {
    "type": "object",
    "properties": {
        **{f"score_{k}": {"type": "integer"} for k, _, _ in RUBRIC},
        "complexity": {"type": "string"},
        "alternative": {"type": "string"},
        "improvements": {"type": "array", "items": {"type": "string"}},
        "interview_question": {"type": "string"},
        "improved_code": {"type": "string"},
    },
    "required": SCHEMA["required"],
    "additionalProperties": False,
}


def _openai_post(body: dict, api_key: str, timeout: float) -> dict:
    req = urllib.request.Request(
        OPENAI_URL, data=json.dumps(body).encode(), method="POST",
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as res:
        return json.loads(res.read())


def ask_openai(prompt: str, api_key: str | None = None, model: str | None = None, timeout: float = OPENAI_TIMEOUT,
               spec: dict | None = None, deadline_at: float | None = None) -> dict:
    api_key = api_key or os.environ["OPENAI_API_KEY"]
    model = model or os.environ.get("OPENAI_MODEL") or OPENAI_DEFAULT_MODEL
    body = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "response_format": {"type": "json_schema",
                            "json_schema": {"name": "structured", "strict": True,
                                            "schema": openai_schema(spec) if spec else OPENAI_SCHEMA}},
        "reasoning_effort": "low",  # 짧은 리뷰라 깊게 생각할 필요 없음 (빠르고 저렴)
    }
    started = time.monotonic()
    try:
        try:
            data = _openai_post(body, api_key, _budget(timeout, deadline_at))
        except urllib.error.HTTPError as e:
            # 모델이 reasoning_effort를 모르면 400 -> 빼고 한 번 더
            if e.code == 400 and "reasoning_effort" in body:
                body.pop("reasoning_effort")
                data = _openai_post(body, api_key,
                                    _budget(max(5.0, timeout - (time.monotonic() - started)), deadline_at))
            else:
                raise
    except urllib.error.HTTPError as e:
        detail = e.read().decode(errors="replace")[:300]
        print(json.dumps({"level": "warn", "openai": e.code, "model": model, "body": detail}, ensure_ascii=False))
        if e.code == 429:
            code = "billing" if "insufficient_quota" in detail else "rate_limited"
        else:
            code = {401: "forbidden", 403: "forbidden", 500: "busy", 503: "busy"}.get(e.code, f"http_{e.code}")
        raise ReviewError(code, detail)
    except (urllib.error.URLError, TimeoutError) as e:
        print(json.dumps({"level": "warn", "openai": "network", "model": model,
                          "seconds": round(time.monotonic() - started, 1), "error": repr(e)}, ensure_ascii=False))
        raise ReviewError("timeout" if isinstance(e, TimeoutError) or "timed out" in repr(e).lower() else "network",
                          repr(e))
    try:
        return json.loads(data["choices"][0]["message"]["content"])
    except (KeyError, IndexError, TypeError, ValueError) as e:
        raise ReviewError("bad_response", repr(e))


# ── 여러 AI 중 되는 것으로 ──
PROVIDERS = {"openai": ("OPENAI_API_KEY", ask_openai), "gemini": ("GEMINI_API_KEY", ask_gemini)}


def available_providers() -> list[str]:
    """AI_PROVIDERS 순서대로, 키가 있는 것만. 기본은 GPT 먼저, 막히면 Gemini"""
    order = [p.strip() for p in os.environ.get("AI_PROVIDERS", "openai,gemini").split(",") if p.strip()]
    return [p for p in order if p in PROVIDERS and os.environ.get(PROVIDERS[p][0])]


def ask_ai(prompt: str, providers: list[str] | None = None, deadline: float | None = None,
           spec: dict | None = None) -> dict:
    """spec: 응답 형식 {"키": "integer|string|array"}. 없으면 코드 리뷰 형식.
    deadline: 모든 AI·재시도를 합친 최대 대기 시간(초). 각 요청의 타임아웃을 남은 시간 안으로 줄인다"""
    deadline_at = time.monotonic() + (AI_DEADLINE if deadline is None else deadline)
    last = ReviewError("no_provider", "AI 키가 없음")
    for name in (providers if providers is not None else available_providers()):
        if deadline_at - time.monotonic() < MIN_ATTEMPT_SECONDS:
            last = ReviewError("timeout", "deadline")
            break
        try:
            kw = {"spec": spec} if spec else {}
            return PROVIDERS[name][1](prompt, deadline_at=deadline_at, **kw)
        except ReviewError as e:
            print(json.dumps({"level": "warn", "provider": name, "error": e.code}))
            last = e  # 어떤 이유든 다음 AI로 넘어간다
    raise last


def language_of(path: str) -> str:
    ext = path.rsplit(".", 1)[-1].lower()
    return {"py": "Python", "java": "Java", "cc": "C++", "cpp": "C++", "c": "C", "js": "JavaScript",
            "ts": "TypeScript", "kt": "Kotlin", "swift": "Swift", "go": "Go", "rs": "Rust",
            "rb": "Ruby", "cs": "C#", "sql": "SQL"}.get(ext, ext)


EXT = {"Python": "py", "Java": "java", "C++": "cpp", "C": "c", "JavaScript": "js", "TypeScript": "ts",
       "Kotlin": "kt", "Swift": "swift", "Go": "go", "Rust": "rs", "Ruby": "rb", "C#": "cs", "SQL": "sql"}


def _score(result: dict) -> tuple[int, list[tuple[str, int, int]]]:
    parts = []
    for k, name, full in RUBRIC:
        try:
            v = int(result.get(f"score_{k}", 0))
        except (TypeError, ValueError):
            v = 0
        parts.append((name, max(0, min(full, v)), full))
    return sum(v for _, v, _ in parts), parts


def score_emoji(total: int) -> str:
    return "🏆" if total >= 90 else "👍" if total >= 75 else "🙂" if total >= 60 else "💪"


def review_view(discord_id: str, title: str, result: dict | None, error: str | None = None,
                language: str = "Python", problem_id: int | None = None) -> dict:
    """채널 무관 리뷰 카드"""
    base = {"mention": discord_id, "title": f"🤖 「{title}」 코드 리뷰", "lines": [], "score": None,
            "breakdown": None, "file": None, "note": None}
    if result is None:
        base["note"] = {
            "rate_limited": "오늘은 AI 리뷰 한도가 찼어요. 내일 다시 리뷰해 드릴게요.",
            "quota": "오늘 쓸 수 있는 AI 횟수를 다 썼어요. 내일 다시 리뷰해 드릴게요.",
            "billing": "AI 키가 결제 연결된 프로젝트 것이라 리뷰를 못 했어요. 무료 프로젝트 키로 바꿔 주세요.",
            "forbidden": "AI 키 권한이 없어서 리뷰를 못 했어요. 키를 확인해 주세요.",
            "timeout": "AI 응답이 너무 늦어서 이번 리뷰는 건너뛰었어요.",
            "busy": "AI 서버가 붐벼서 이번 리뷰는 건너뛰었어요.",
        }.get(error, "이번에는 리뷰를 만들지 못했어요.")
        return base

    total, parts = _score(result)
    lines = [f"⏱ {result.get('complexity', '').strip()}", f"💡 {result.get('alternative', '').strip()}"]
    lines += [f"🧹 {s.strip()}" for s in (result.get("improvements") or [])[:3] if s.strip()]
    lines.append(f"🎤 면접 질문: {result.get('interview_question', '').strip()}")

    code = (result.get("improved_code") or "").strip()
    if code.startswith("```"):  # 모델이 코드 블록 표시를 붙여 오면 떼어 낸다
        code = code.split("\n", 1)[1] if "\n" in code else ""
        code = code.rsplit("```", 1)[0].rstrip()
    file = None
    if code and total < PASS_SCORE:
        name = f"SPOILER_{problem_id or 'review'}_improved.{EXT.get(language, 'txt')}"
        file = {"name": name, "content": code + "\n"}

    base.update(
        score=total,
        breakdown=" · ".join(f"{n} {v}/{f}" for n, v, f in parts),
        lines=[l[:300] for l in lines],
        file=file,
    )
    return base
