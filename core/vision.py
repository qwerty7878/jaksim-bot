"""사진을 함께 보내는 AI 호출 (인증 사진 확인용). OpenAI 먼저, 막히면 Gemini.

사진은 디스코드 CDN 주소를 AI에 넘기지 않고 직접 받아 base64로 보낸다 (주소 만료·외부 접근 문제 방지).
폰 원본처럼 큰 사진과 아이폰 HEIC는 봇이 줄인 JPEG로 바꿔 보낸다 (사용자가 용량을 신경 쓰지 않게).
"""

import base64
import io
import json
import os
import time
import urllib.error
import urllib.request

from core.review import (AI_DEADLINE, GEMINI_URL, OPENAI_DEFAULT_MODEL, OPENAI_TIMEOUT, OPENAI_URL, ReviewError, _budget,
                         available_providers, gemini_schema, openai_schema)

MAX_DOWNLOAD_BYTES = 50 * 1024 * 1024  # Lambda 메모리(512MB) 보호용
MAX_SIDE = 2048  # 긴 변. 시계·앱 화면 글자를 읽기에 충분하다
KEEP_BYTES = 2 * 1024 * 1024  # 이보다 작고 AI가 읽는 형식이면 그대로 보낸다
AI_MIMES = {"image/jpeg", "image/png", "image/webp"}
# 펼치면 픽셀당 3바이트 이상 → 화소 상한. 일반 JPEG는 줄이면서 읽으므로(draft) 2억 화소 폰 사진도 된다
MAX_PIXELS = 50_000_000
MAX_JPEG_PIXELS = 210_000_000
SMALL_MEMORY_HEIC_PIXELS = 25_000_000  # 48MP HEIC는 600MB쯤 써서 Lambda 1024MB부터 연다


def download(url: str, timeout: float = 10.0) -> tuple[bytes, str]:
    started = time.monotonic()
    req = urllib.request.Request(url, headers={"User-Agent": "jaksim-bot/0.2"})
    with urllib.request.urlopen(req, timeout=timeout) as res:
        data = res.read(MAX_DOWNLOAD_BYTES + 1)
        mime = res.headers.get("Content-Type", "image/jpeg").split(";")[0].strip().lower()
    if len(data) > MAX_DOWNLOAD_BYTES:
        raise ReviewError("too_large", f"{mime} {MAX_DOWNLOAD_BYTES}바이트 초과")
    received = time.monotonic()
    small, small_mime = shrink(data, mime)
    print(json.dumps({"level": "info", "photo": mime, "bytes": len(data), "sent_bytes": len(small),
                      "download_s": round(received - started, 1), "shrink_s": round(time.monotonic() - received, 1)}))
    return small, small_mime


def _pixel_limit(img) -> int:
    """Lambda 메모리가 모자라 응답 없이 죽지 않도록 형식별로 여는 화소 상한"""
    if img.format in ("JPEG", "MPO") and not img.info.get("progressive"):
        return MAX_JPEG_PIXELS
    if img.format == "HEIF" and int(os.environ.get("AWS_LAMBDA_FUNCTION_MEMORY_SIZE", "1024")) < 1024:
        return SMALL_MEMORY_HEIC_PIXELS
    return MAX_PIXELS


def shrink(data: bytes, mime: str) -> tuple[bytes, str]:
    """AI에 보낼 크기로 줄인 JPEG. 이미 작고 AI가 읽는 형식이면 그대로"""
    if len(data) <= KEEP_BYTES and mime in AI_MIMES:
        return data, mime
    from PIL import Image, ImageOps  # 사진 인증 때만 불러온다 (다른 명령의 첫 실행이 느려지지 않게)
    from pillow_heif import register_heif_opener
    register_heif_opener(thumbnails=False)
    Image.MAX_IMAGE_PIXELS = None  # 아래에서 형식별로 직접 확인한다
    try:
        with Image.open(io.BytesIO(data)) as img:
            if img.width * img.height > _pixel_limit(img):
                raise ReviewError("too_large", f"{mime} {img.width}x{img.height}")
            img.draft("RGB", (MAX_SIDE, MAX_SIDE))
            img.thumbnail((MAX_SIDE, MAX_SIDE))
            out = ImageOps.exif_transpose(img)  # 눕혀 저장된 폰 사진을 바로 세운다
            if out.mode != "RGB":  # 투명한 부분은 흰 바탕으로
                rgba = out.convert("RGBA")
                out = Image.new("RGB", rgba.size, "white")
                out.paste(rgba, mask=rgba.getchannel("A"))
            buf = io.BytesIO()
            out.save(buf, "JPEG", quality=85)
    except (OSError, ValueError, SyntaxError) as e:  # 깨졌거나 모르는 형식
        raise ReviewError("bad_image", f"{mime} {len(data)}바이트 {e!r}"[:200]) from e
    return buf.getvalue(), "image/jpeg"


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
                "name": "structured", "strict": True, "schema": openai_schema(spec)}},
            "reasoning_effort": "low"}  # 보이는 것만 확인하면 돼서 깊게 생각할 필요 없음 (빠르고 저렴)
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
        started = time.monotonic()
        try:
            result = (_openai if name == "openai" else _gemini)(prompt, image, mime, spec, attempt)
            print(json.dumps({"level": "info", "vision": name, "seconds": round(time.monotonic() - started, 1)}))
            return result
        except (urllib.error.URLError, TimeoutError, KeyError, IndexError, ValueError) as e:
            print(json.dumps({"level": "warn", "vision": name, "seconds": round(time.monotonic() - started, 1),
                              "error": repr(e)[:200]}))
            last = ReviewError("vision_failed", repr(e))
    raise last
