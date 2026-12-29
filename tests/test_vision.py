"""인증 사진 줄이기: 폰 원본·HEIC도 AI에 보낼 수 있는 크기의 JPEG로"""
import io
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PIL import Image  # noqa: E402

from core import vision  # noqa: E402
from core.review import ReviewError  # noqa: E402


def _encode(img, fmt, **kw):
    buf = io.BytesIO()
    img.save(buf, fmt, **kw)
    return buf.getvalue()


def _open(data):
    return Image.open(io.BytesIO(data))


def test_over_8mb_phone_photo_is_shrunk():
    noise = Image.effect_noise((4000, 3000), 90).convert("RGB")
    raw = _encode(noise, "JPEG", quality=97)
    assert len(raw) > 8 * 1024 * 1024  # 예전에 too_large 로 막히던 크기
    data, mime = vision.shrink(raw, "image/jpeg")
    out = _open(data)
    assert mime == "image/jpeg" and out.format == "JPEG"
    assert out.size == (2048, 1536) and len(data) < 4 * 1024 * 1024


def test_rotated_photo_is_turned_upright():
    img = Image.new("RGB", (3000, 2000), "blue")
    img.paste("red", (0, 0, 1500, 2000))
    exif = Image.Exif()
    exif[274] = 6  # 시계 방향으로 90도 돌려 보여 주는 사진
    raw = _encode(img, "JPEG", exif=exif)
    out = _open(vision.shrink(raw, "application/octet-stream")[0])
    assert out.height > out.width
    assert out.getpixel((out.width // 2, 50))[0] > 200  # 왼쪽(빨강)이 위로


def test_heic_becomes_jpeg():
    import pillow_heif
    pillow_heif.register_heif_opener()
    raw = _encode(Image.new("RGB", (640, 480), "green"), "HEIF")
    data, mime = vision.shrink(raw, "image/heic")
    assert mime == "image/jpeg" and _open(data).size == (640, 480)


def test_transparent_png_gets_white_background():
    raw = _encode(Image.new("RGBA", (3000, 100), (0, 0, 0, 0)), "PNG")
    out = _open(vision.shrink(raw, "image/x-png")[0])
    assert min(out.getpixel((10, 10))) > 250


def test_small_photo_is_sent_as_is():
    assert vision.shrink(b"img", "image/png") == (b"img", "image/png")


def test_unreadable_and_huge_images_raise_clear_codes(monkeypatch):
    with pytest.raises(ReviewError) as e:
        vision.shrink(b"not an image", "image/heic")
    assert e.value.code == "bad_image"
    monkeypatch.setattr(vision, "MAX_PIXELS", 100)
    with pytest.raises(ReviewError) as e:
        vision.shrink(_encode(Image.new("RGB", (20, 20)), "BMP"), "image/bmp")
    assert e.value.code == "too_large"


def test_heic_limit_follows_lambda_memory(monkeypatch):
    import pillow_heif
    pillow_heif.register_heif_opener()
    raw = _encode(Image.new("RGB", (640, 480), "green"), "HEIF")
    monkeypatch.setattr(vision, "SMALL_MEMORY_HEIC_PIXELS", 1000)
    monkeypatch.setenv("AWS_LAMBDA_FUNCTION_MEMORY_SIZE", "512")
    with pytest.raises(ReviewError) as e:
        vision.shrink(raw, "image/heic")
    assert e.value.code == "too_large"
    monkeypatch.setenv("AWS_LAMBDA_FUNCTION_MEMORY_SIZE", "1024")
    assert vision.shrink(raw, "image/heic")[1] == "image/jpeg"


def test_openai_photo_call_uses_low_effort_and_logs_time(monkeypatch, capsys):
    sent = {}
    monkeypatch.setenv("OPENAI_API_KEY", "k")
    monkeypatch.setenv("AI_PROVIDERS", "openai")

    def post(url, body, headers, timeout):
        sent.update(body)
        return {"choices": [{"message": {"content": '{"ok": "yes"}'}}]}
    monkeypatch.setattr(vision, "_post", post)
    assert vision.ask_vision("p", b"img", "image/png", {"ok": "string"}) == {"ok": "yes"}
    assert sent["reasoning_effort"] == "low" and '"seconds"' in capsys.readouterr().out
