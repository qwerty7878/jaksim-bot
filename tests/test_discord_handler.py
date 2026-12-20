"""디스코드 서명 검증과 /ping 응답을 로컬에서 확인하는 테스트.

실제 디스코드 키 없이, 테스트용 키 쌍을 만들어 디스코드처럼 서명한 요청을 보낸다.
실행: python -m pytest -q
"""

import importlib
import json
import os
import sys
import time

import pytest
from nacl.signing import SigningKey

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "functions", "discord_handler"))

SIGNING_KEY = SigningKey.generate()
os.environ["DISCORD_PUBLIC_KEY"] = SIGNING_KEY.verify_key.encode().hex()

handler_module = importlib.import_module("handler")


def _event(payload: dict, signing_key: SigningKey = SIGNING_KEY) -> dict:
    body = json.dumps(payload)
    timestamp = str(int(time.time()))
    signature = signing_key.sign(f"{timestamp}{body}".encode()).signature.hex()
    return {
        "headers": {
            "X-Signature-Ed25519": signature,
            "X-Signature-Timestamp": timestamp,
            "Content-Type": "application/json",
        },
        "body": body,
        "isBase64Encoded": False,
    }


def test_ping_verification_returns_pong():
    res = handler_module.handler(_event({"type": 1}), None)
    assert res["statusCode"] == 200
    assert json.loads(res["body"]) == {"type": 1}


def test_ping_command_returns_message():
    payload = {
        "type": 2,
        "data": {"name": "ping"},
        "member": {"user": {"id": "1234"}},
    }
    res = handler_module.handler(_event(payload), None)
    body = json.loads(res["body"])
    assert res["statusCode"] == 200
    assert body["type"] == 4
    assert "pong" in body["data"]["content"]


def test_wrong_signature_is_rejected():
    other_key = SigningKey.generate()
    res = handler_module.handler(_event({"type": 1}, other_key), None)
    assert res["statusCode"] == 401


def test_missing_signature_is_rejected():
    res = handler_module.handler({"headers": {}, "body": "{}"}, None)
    assert res["statusCode"] == 401


class _Ctx:
    function_name = "discord-handler-test"


def test_slow_command_is_deferred_then_edited(monkeypatch):
    invoked, edited = [], []
    monkeypatch.setattr(handler_module, "_invoke_async", lambda fn, p: invoked.append((fn, p)))
    monkeypatch.setattr(handler_module, "_edit_original", lambda app, tok, c: edited.append((app, tok, c)))
    monkeypatch.setattr(handler_module, "_get_deps", lambda: {})
    monkeypatch.setattr(handler_module, "handle_command", lambda name, uid, opts, **kw: f"{name}:{uid}:{opts}")

    payload = {
        "type": 2, "application_id": "app1", "token": "tok1",
        "data": {"name": "등록", "options": [{"name": "백준아이디", "value": "hj"}]},
        "member": {"user": {"id": "42"}},
    }
    res = handler_module.handler(_event(payload), _Ctx())
    body = json.loads(res["body"])
    assert body["type"] == 5 and body["data"]["flags"] == 64
    fn, job = invoked[0]
    assert fn == "discord-handler-test" and job["deferred"]["token"] == "tok1"

    handler_module.handler(job, _Ctx())  # 비동기 호출 흉내
    assert edited == [("app1", "tok1", "등록:42:{'백준아이디': 'hj'}")]


def test_deferred_error_still_edits_message(monkeypatch):
    edited = []
    monkeypatch.setattr(handler_module, "_edit_original", lambda app, tok, c: edited.append(c))
    monkeypatch.setattr(handler_module, "_get_deps", lambda: {})

    def boom(*a, **k):
        raise RuntimeError("x")
    monkeypatch.setattr(handler_module, "handle_command", boom)
    handler_module.handler({"deferred": {"name": "등록", "discord_id": "1", "options": {},
                                         "application_id": "a", "token": "t"}}, _Ctx())
    assert "문제가 생겼어요" in edited[0]
