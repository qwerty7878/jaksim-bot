"""미션 메시지 구성: 공통·직무 상자, [인증] 버튼과 사진 입력 창, 디스코드 한도"""
import datetime as dt
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

import test_discord_handler as td  # noqa: E402
from channels import discord  # noqa: E402
from core.mission import mission_view  # noqa: E402
from fakes import HubRepoFake  # noqa: E402

h = td.handler_module
D = dt.date(2026, 12, 29)
IV = {"type": "interview", "track": "cs_basic", "id": 1, "title": "GC란?", "status": "todo"}
HABITS = [{"type": "habit", "kind": k, "id": f"habit-{k}", "title": k, "verifier": "proof_ai", "status": "todo"}
          for k in ("wake", "apply", "exercise", "scrap")]
ITEMS = [{"type": "algorithm", "id": 1, "title": "합", "level": 8, "status": "todo"}, IV,
         {"type": "cert", "title": "정처기 공부", "dday": 5, "status": "todo"}, *HABITS]


class Ctx:
    function_name = "fn"


def _count(msg):
    return sum(1 for _ in discord._walk(msg["components"]))


def test_common_and_job_missions_are_separate_boxes():
    items = [dict(i) for i in ITEMS]
    items[3]["status"] = "done"  # 기상 완료
    msg = discord.mission_message(mission_view("42", D, items, job="backend"))
    boxes = [c for c in msg["components"] if c["type"] == 17]
    common, job = (discord.message_text({"components": [b]}) for b in boxes)
    assert "🌱 공통 미션  1/5" in common and "정처기" in common and "GC란?" not in common
    assert "💼 직무 미션 · 백엔드" in job and "0/2" in job and "합" in job and "기상" not in job
    ids = [c["accessory"]["custom_id"] for c in boxes[0]["components"] if c["type"] == 9]
    assert ids == [f"pf:42:20261229:{k}" for k in ("cert", "apply", "exercise", "scrap")]  # 끝난 기상은 버튼 없음
    assert msg["components"][-1]["components"][0]["custom_id"].startswith("st:")  # 공부하러 가기는 상자 밖
    assert msg["flags"] == discord.COMPONENTS_V2 and "content" not in msg


def test_component_limit_even_with_every_setting_at_max():
    many = [{**ITEMS[0], "id": i} for i in range(8)] + [{**IV, "id": i} for i in range(9)] + \
        [{**ITEMS[2], "title": f"자격증 {i}"} for i in range(3)] + HABITS
    msg = discord.mission_message(mission_view("42", D, many, notes=["메모"]))
    assert _count(msg) <= discord.MAX_COMPONENTS
    shown = json.dumps(msg)
    assert all(f"iv:42:20261229:{i}" in shown for i in range(8, 17)) and shown.count('"pf:') == 7
    assert all(len(c["components"]) <= 5 for c in discord._walk(msg["components"]) if c["type"] == 1)


def test_plain_webhook_gets_text_and_old_message_is_converted(monkeypatch):
    sent = []
    monkeypatch.setattr(discord, "_send", lambda url, method, payload: sent.append((url, payload)) or {"id": "1"})
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "https://hook/default")
    msg = discord.mission_message(mission_view("42", D, ITEMS))
    discord.post("https://hook/default", msg)
    assert "공통 미션" in sent[0][1]["content"] and not {"components", "flags"} & set(sent[0][1])
    discord.edit("https://hook/default", "M", msg)
    assert "공통 미션" in sent[1][1]["content"]
    discord.edit("https://hook/bot#thread=9", "M", msg)
    assert sent[2][1]["content"] is None and sent[2][1]["components"] and "with_components=true" in sent[2][0]


def test_proof_button_opens_upload_and_submits_job(monkeypatch):
    from core import mission as mission_mod
    jobs = []
    monkeypatch.setattr(h, "_get_deps", lambda: {"repo": HubRepoFake()})
    monkeypatch.setattr(mission_mod, "today_kst", lambda: D)
    monkeypatch.setattr(h, "_invoke_async", lambda fn, payload: jobs.append(payload["deferred"]))

    def send(type_, data, who="42"):
        payload = {"type": type_, "application_id": "a", "token": "t", "member": {"user": {"id": who}}, "data": data}
        return json.loads(h.handler(td._event(payload), Ctx())["body"])
    modal = send(3, {"custom_id": "pf:42:20261229:exercise"})
    assert modal["type"] == 9 and modal["data"]["custom_id"] == "proof:exercise"
    assert modal["data"]["components"][0]["component"]["type"] == 19
    assert "본인" in send(3, {"custom_id": "pf:42:20261229:exercise"}, who="7")["data"]["content"]
    assert "지난 미션" in send(3, {"custom_id": "pf:42:20261228:exercise"})["data"]["content"]
    assert len(send(3, {"custom_id": "pf:42:20261229:scrap"})["data"]["components"]) == 2

    res = send(5, {"custom_id": "proof:exercise",
                   "components": [{"type": 18, "component": {"type": 19, "custom_id": "photo", "values": ["11"]}}],
                   "resolved": {"attachments": {"11": {"url": "https://cdn/a.png", "content_type": "image/png"}}}})
    assert res["type"] == 5 and res["data"]["flags"] == 64
    assert jobs[0]["name"] == "proof" and jobs[0]["options"]["종류"] == "exercise"
    assert jobs[0]["attachment"] == {"url": "https://cdn/a.png", "content_type": "image/png"}
    send(5, {"custom_id": "proof:scrap", "components": [
        {"type": 18, "component": {"type": 4, "custom_id": "link", "value": "https://n/a"}},
        {"type": 18, "component": {"type": 4, "custom_id": "summary", "value": "요약"}}]})
    assert jobs[1]["options"] == {"종류": "scrap", "링크": "https://n/a", "내용": "요약"} and jobs[1]["attachment"] is None
