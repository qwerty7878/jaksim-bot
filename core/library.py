"""개발 라운지의 'CS 공부 자료' 글: 분야별로 글 하나씩, 질문마다 읽을 글 링크. 채널과 무관한 내용 + 봇으로 올리기.

- 내용: 면접 질문 은행(cs_basic) + data/study_links.json. 본문은 옮기지 않고 링크만, 채점 핵심은 싣지 않는다
- 한 번 올린 글은 다시 올리지 않고 고친다. 내용이 그대로면 아무것도 하지 않는다 (여러 번 실행해도 안전)
- 저장: GUILD#<서버>/LIBRARY 에 분야별 {threadId, messageIds, where: {질문 id: 메시지 위치}, hash}
"""
import hashlib
import json
import time
import urllib.parse

from core.interview import load_bank
from core.study import load_links

TAG, TAG_EMOJI = "공부자료", "📚"  # 멤버가 직접 공유하는 글에도 고를 수 있다
FAMILY = "dev"  # 이 직군의 라운지에만 올린다
EMOJI = {"자바": "☕", "스프링·웹": "🌱", "네트워크": "🌐", "데이터베이스": "🗄️", "운영체제": "🖥️", "객체지향·설계": "🧩",
         "자료구조": "🧱", "알고리즘": "🧮", "컴퓨터 구조": "⚙️"}
PAGE_CHARS = 3900  # 디스코드 임베드 설명 한도 4096
SEND_GAP = 1.0  # 초. 이어서 올릴 때 디스코드 호출 한도에 걸리지 않게


def search_url(title: str) -> str:
    return "https://www.google.com/search?" + urllib.parse.urlencode({"q": title[:60]})


def _entry(n: int, q: dict, docs: list[dict]) -> str:
    esc = lambda t: t.replace("[", "(").replace("]", ")")  # noqa: E731
    lines = [f"**{n}. {q['title']}**"]
    lines += [f"- [{esc(d['name'])[:80]}]({d['url']})" + (f" · '{esc(d['heading'])[:60]}' 부분" if d["heading"] else "")
              for d in docs] or [f"- 🔎 [구글에서 찾아보기]({search_url(q['title'])})"]
    return "\n".join(lines)


def build() -> list[dict]:
    """[{category, title, messages: [디스코드 메시지], where: {질문 id: 메시지 위치}, count}] 질문이 많은 분야부터"""
    links, groups = load_links(), {}
    for q in load_bank("cs_basic"):
        groups.setdefault(q["category"], []).append(q)
    out = []
    for cat, qs in sorted(groups.items(), key=lambda g: -len(g[1])):
        pages, where = [""], {}
        for n, q in enumerate(qs, 1):
            text = _entry(n, q, links.get(str(q["id"]), []))
            if pages[-1] and len(pages[-1]) + len(text) + 2 > PAGE_CHARS:
                pages.append("")
            pages[-1] += ("\n\n" if pages[-1] else "") + text
            where[str(q["id"])] = len(pages) - 1
        messages = [{"content": "", "embeds": [{"description": p, "color": 0x5865F2}], "allowed_mentions": {"parse": []}}
                    for p in pages]
        messages[0]["content"] = (f"면접 질문 {len(qs)}개와 읽을 글을 모았어요. 읽고 나서 미션의 **[답변]** 버튼으로 답해 보세요.\n"
                                  "-# 공개 저장소(MIT)의 글 링크라 질문과 조금 다를 수 있어요 · 더 좋은 자료는 댓글로 알려 주세요")
        out.append({"category": cat, "title": f"{EMOJI.get(cat, '📚')} [CS 자료] {cat}", "messages": messages,
                    "where": where, "count": len(qs)})
    return out


def _hash(post: dict) -> str:
    return hashlib.sha256(json.dumps([post["title"], post["messages"]], ensure_ascii=False).encode()).hexdigest()[:16]


def ensure_tag(repo, bot, cfg: dict) -> str | None:
    """라운지에 '공부자료' 태그가 없으면 만든다 (기존 태그는 그대로). 실패해도 글은 올린다"""
    tags = (cfg.get("loungeTags") or {}).get(FAMILY) or {}
    if tags.get(TAG):
        return tags[TAG]
    forum_id = cfg["lounges"][FAMILY]
    try:
        current = bot.get_channel(forum_id).get("available_tags") or []
        if not any(t["name"] == TAG for t in current):
            current = bot.edit_channel(forum_id, available_tags=[
                *current, {"name": TAG, "emoji_name": TAG_EMOJI}])["available_tags"]
    except Exception as e:
        print(json.dumps({"level": "warn", "library_tag": repr(e)[:200]}, ensure_ascii=False))
        return None
    cfg["loungeTags"] = {**(cfg.get("loungeTags") or {}), FAMILY: {t["name"]: t["id"] for t in current}}
    repo.save_guild_config(cfg["guildId"], cfg)
    return cfg["loungeTags"][FAMILY].get(TAG)


def _publish(bot, forum_id: str, post: dict, saved: dict, save, sleep, tag: str | None = None) -> str:
    """글 하나를 올리거나 고친다. 중간에 멈춰도 이어서 할 수 있게 메시지마다 save 한다"""
    new = not saved.get("threadId")
    if new:
        tid = bot.start_forum_post(forum_id, post["title"], post["messages"][0], [tag] if tag else [])["id"]
        saved.update(threadId=tid, messageIds=[tid], tag=tag)  # 포럼 글은 스레드 ID = 첫 메시지 ID
        save()
    else:
        bot.edit_channel(saved["threadId"], archived=False)  # 오래돼 보관된 글은 열어야 고칠 수 있다
    ids = saved["messageIds"]
    for i, msg in enumerate(post["messages"]):
        if i == 0 and new:
            continue
        sleep(SEND_GAP)
        if i < len(ids):
            bot.edit_message(saved["threadId"], ids[i], msg)
        else:
            ids.append(bot.send(saved["threadId"], msg)["id"])
            save()
    for extra in ids[len(post["messages"]):]:  # 내용이 줄어 남은 메시지
        bot.edit_message(saved["threadId"], extra, {"content": "-# (자료가 위로 합쳐졌어요)", "embeds": []})
    saved.update(where=post["where"], hash=_hash(post))
    save()
    return "created" if new else "updated"


def run(repo, bot, sleep=time.sleep) -> dict:
    """허브마다 개발 라운지에 분야별 글을 올리거나 고친다"""
    count = {"created": 0, "updated": 0, "same": 0, "failed": 0, "tagged": 0}
    posts = build()
    for cfg in repo.list_guild_configs():
        forum_id = (cfg.get("lounges") or {}).get(FAMILY)
        if not forum_id:
            continue
        gid = cfg["guildId"]
        lib = repo.get_library(gid)
        tag = ensure_tag(repo, bot, cfg)
        for post in posts:
            saved = lib.setdefault(post["category"], {})
            if tag and saved.get("threadId") and saved.get("tag") != tag:  # 태그가 생기기 전에 올린 글
                try:
                    bot.edit_channel(saved["threadId"], archived=False, applied_tags=[tag])
                    saved["tag"] = tag
                    repo.save_library(gid, lib)
                    count["tagged"] += 1
                except Exception as e:
                    print(json.dumps({"level": "warn", "library_tag": post["category"], "error": repr(e)[:200]}, ensure_ascii=False))
                sleep(SEND_GAP)
            if saved.get("hash") == _hash(post):
                count["same"] += 1
                continue
            try:
                try:
                    result = _publish(bot, forum_id, post, saved, lambda: repo.save_library(gid, lib), sleep, tag)
                except Exception as e:
                    if getattr(e, "status", None) != 404 or not saved.get("threadId"):
                        raise
                    saved.clear()  # 사람이 글을 지웠으면 새로 올린다
                    result = _publish(bot, forum_id, post, saved, lambda: repo.save_library(gid, lib), sleep, tag)
                count[result] += 1
            except Exception as e:
                count["failed"] += 1
                print(json.dumps({"level": "error", "library": post["category"], "error": repr(e)[:200]}, ensure_ascii=False))
            sleep(SEND_GAP)
    print(json.dumps({"level": "info", "library": count}))
    return {"job": "library", **count}


def link_for(library: dict, guild_id: str, question: dict) -> dict | None:
    """그 질문이 실린 라운지 글의 바로 그 메시지 {category, url}. 아직 올리지 않았으면 None"""
    for cat, saved in (library or {}).items():
        at = (saved.get("where") or {}).get(str(question.get("id")))
        if at is not None and int(at) < len(saved.get("messageIds") or []):
            return {"category": cat,
                    "url": f"https://discord.com/channels/{guild_id}/{saved['threadId']}/{saved['messageIds'][int(at)]}"}
    return None
