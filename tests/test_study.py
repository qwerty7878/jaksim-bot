"""미션 메시지의 [공부하러 가기]: 질문별 자료와 버튼 흐름"""
import datetime as dt
import json

from channels import discord
from core import study
from core.interview import load_bank
from core.mission import mission_view
from eval.rag import study_links
from fakes import HubRepoFake
from test_discord_handler import _event, handler_module as h

D = dt.date(2026, 12, 26)
ITEMS = [{"type": "interview", "track": "personality", "id": 1, "title": "자기소개", "status": "todo"},
         {"type": "interview", "track": "cs_basic", "id": 41, "title": "DNS를 설명해 주세요.", "status": "todo"},
         {"type": "interview", "track": "cs_basic", "id": 42, "title": "통과한 질문", "status": "done"},
         {"type": "interview", "track": "cs_basic", "id": 110, "title": "N+1 문제", "status": "todo"},
         {"type": "interview", "track": "cs_advanced", "id": 3, "title": "심화 질문", "pageId": "ab-cd", "status": "todo"}]


def test_links_file_covers_question_bank():
    links = study.load_links()
    assert set(links) == {str(q["id"]) for q in load_bank("cs_basic")}
    docs = [d for v in links.values() for d in v]
    assert all(d["url"].startswith("https://github.com/") and "/blob/" in d["url"] and set(d) == {"name", "heading", "url"}
               and not set("() []") & set(d["url"]) for d in docs)  # 괄호·공백이 있으면 디스코드 링크가 깨진다
    assert all(len(v) <= study_links.MAX_DOCS for v in links.values())


def test_rank_orders_docs_and_drops_weak_ones():
    u = "https://github.com/x/y/blob/abc/"
    sec = lambda t, p: {"title": t, "url": u + p}  # noqa: E731
    entry = {"keys": [{"chunks": ["1", "2", "3"]}, {"chunks": ["1", "2"]}],
             "chunks": {"1": [{"section": "a"}, {"section": "b"}], "2": [{"section": "c"}], "3": [{"section": "d"}]},
             "sections": {"a": sec("DNS › DNS", "Web%20A/DNS.md"), "b": sec("DNS › 동작", "Web%20A/DNS.md"),
                          "c": sec("README › Index › 인덱스", "Database/README.md"), "d": sec("OAuth", "Web/OAuth.md")}}
    assert [(d["name"], d["heading"]) for d in study_links.rank(entry)] == [("DNS", ""), ("Database", "인덱스")]


def test_button_shows_materials_only_to_owner(monkeypatch):
    repo = HubRepoFake()
    repo.missions[(repo.ensure_user("42"), D)] = {"items": ITEMS}
    monkeypatch.setattr(h, "_get_deps", lambda: {"repo": repo})
    rows = discord.mission_message(mission_view("42", D, ITEMS))["components"]
    cid = rows[-1]["components"][0]["custom_id"]
    assert cid == "st:42:20261226" and rows[-1]["type"] == 1

    def click(who, c=cid):
        return json.loads(h.handler(_event({"type": 3, "application_id": "a", "token": "t",
                                            "member": {"user": {"id": who}}, "data": {"custom_id": c}}), None)["body"])["data"]
    assert "본인" in click("99")["content"]
    data = click("42")
    assert data["flags"] == 64
    dns, n1, adv = data["embeds"]  # 인성과 통과한 질문은 빠진다
    assert dns["title"] == "📘 DNS를 설명해 주세요." and "DNS.md" in dns["description"]
    assert "찾아 둔 글이 없는" in n1["description"] and "https://www.notion.so/abcd" in adv["description"]
    assert all("google.com/search?q=" in e["description"] for e in data["embeds"])
    shown = json.dumps(data, ensure_ascii=False)
    assert not any(k in shown for k in next(q for q in load_bank("cs_basic") if q["id"] == 41)["key"])  # 답은 미리 안 보임
    assert "찾지 못했어요" in click("42", "st:42:x")["content"] and "없어요" in click("42", "st:42:20261201")["content"]


def test_all_passed_shows_everything_and_no_button_without_cs():
    assert len(study.materials([{**i, "status": "done"} for i in ITEMS])) == 4
    assert mission_view("42", D, ITEMS[:1])["study"] is None
    assert "st:" not in json.dumps(discord.mission_message(mission_view("42", D, ITEMS[:1])))


def test_message_fits_discord_limit():
    big = [{"track": "cs_basic", "title": "가" * 300, "search": "https://g/" + "b" * 500,
            "docs": [{"name": "나" * 90, "heading": "다" * 90, "url": "https://github.com/" + "a" * 400}] * 3}] * 10
    embeds = discord.study_message(big)["embeds"]
    assert embeds and sum(len(e["title"]) + len(e["description"]) for e in embeds) <= 6000
    assert all(len(e["description"]) <= 4096 and "구글" in e["description"] for e in embeds)
