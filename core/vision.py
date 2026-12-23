"""사진을 함께 보내는 AI 호출 (인증 사진 확인용). OpenAI 먼저, 막히면 Gemini.

사진은 디스코드 CDN 주소를 AI에 넘기지 않고 직접 받아 base64로 보낸다 (주소 만료·외부 접근 문제 방지).
"""

import base64
import json
import os
import time
import urllib.error
import urllib.request

from core.review import (AI_DEADLINE, GEMINI_URL, OPENAI_DEFAULT_MODEL, OPENAI_TIMEOUT, OPENAI_URL, ReviewError, _budget,
                         available_providers, gemini_schema, openai_schema)

MAX_IMAGE_BYTES = 8 * 1024 * 1024


def download(url: str, timeout: float = 10.0) -> tuple[bytes, str]:
    req = urllib.request.Request(url, headers={"User-Agent": "jaksim-bot/0.2"})
    with urllib.request.urlopen(req, timeout=timeout) as res:
        data = res.read(MAX_IMAGE_BYTES + 1)
        if len(data) > MAX_IMAGE_BYTES:
            raise ReviewError("too_large", "사진이 8MB를 넘음")
        return data, res.headers.get("Content-Type", "image/jpeg").split(";")[0]


def _post(url: str, body: dict, headers: dict, timeout: float) -> dict:
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", **headers})
    with urllib.request.urlopen(req, timeout=timeout) as res:
        return json.loads(res.read())


def _openai(prompt: str, image: bytes, mime: str, spec: dict, timeout: float) -> dict:
    b64 = base64.b64encode(image).decode()
    body = {"model": os.environ.get("OPENAI_MODEL") or OPENAI_DEFAULT_MODEL,
            "messages": [{"role": "user", "content": [
                {"type": "text", "text": prompt},
                {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}}]}],
            "response_format": {"type": "json_schema", "json_schema": {
                "name": "structured", "strict": True, "schema": openai_schema(spec)}}}
    data = _post(OPENAI_URL, body, {"Authorization": f"Bearer {os.environ['OPENAI_API_KEY']}"}, timeout)
    return json.loads(data["choices"][0]["message"]["content"])


def _gemini(prompt: str, image: bytes, mime: str, spec: dict, timeout: float) -> dict:
    model = os.environ.get("GEMINI_MODEL") or "gemini-flash-latest"
    body = {"contents": [{"parts": [{"text": prompt},
                                    {"inline_data": {"mime_type": mime, "data": base64.b64encode(image).decode()}}]}],
            "generationConfig": {"responseMimeType": "application/json", "responseSchema": gemini_schema(spec)}}
    data = _post(GEMINI_URL.format(model=model), body, {"x-goog-api-key": os.environ["GEMINI_API_KEY"]}, timeout)
    return json.loads(data["candidates"][0]["content"]["parts"][0]["text"])


def ask_vision(prompt: str, image: bytes, mime: str, spec: dict, timeout: float = 40.0,
               deadline: float | None = None) -> dict:
    """AI를 차례로 시도하되 모두 합쳐 deadline(기본 AI_DEADLINE)초를 넘기지 않는다"""
    deadline_at = time.monotonic() + (AI_DEADLINE if deadline is None else deadline)
    last = ReviewError("no_provider", "AI 키가 없음")
    for name in available_providers():
        try:
            # GPT는 상한을 둬서 마감 안에 Gemini도 시도할 시간을 남긴다
            attempt = _budget(min(timeout, OPENAI_TIMEOUT) if name == "openai" else timeout, deadline_at)
        except ReviewError as e:
            last = e
            break
        try:
            return (_openai if name == "openai" else _gemini)(prompt, image, mime, spec, attempt)
        except (urllib.error.URLError, TimeoutError, KeyError, IndexError, ValueError) as e:
            print(json.dumps({"level": "warn", "vision": name, "error": repr(e)[:200]}))
            last = ReviewError("vision_failed", repr(e))
    raise last
