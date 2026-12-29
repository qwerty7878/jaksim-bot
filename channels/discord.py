"""디스코드 전용 출력 (메시지 모양 + 웹훅 전송/수정). core에는 디스코드 코드를 두지 않는다."""

import json
import os
import urllib.request
import uuid

UA = "DiscordBot (daily-study-bot, 0.2)"


COMPONENTS_V2 = 1 << 15  # 이 표시가 있으면 content 없이 components 만으로 메시지를 그린다
MAX_COMPONENTS = 40  # 디스코드 한도 (안쪽 부품까지 모두 센다)
GROUP_COLORS = {"common": 0x57F287, "job": 0x5865F2}


def _text(content: str) -> dict:
    return {"type": 10, "content": content}


def _button(b: dict, style: int = 1) -> dict:
    return {"type": 2, "style": style, "custom_id": b["custom_id"], "label": b["label"][:80]}


def _walk(components: list[dict]):
    for c in components:
        yield c
        yield from _walk(c.get("components") or [])
        if c.get("accessory"):
            yield c["accessory"]


def message_text(msg: dict) -> str:
    """메시지의 글만 모은다 (버튼을 쓸 수 없는 웹후크·테스트용)"""
    return msg.get("content") or "\n".join(c["content"] for c in _walk(msg.get("components") or []) if c["type"] == 10)


def _mission_row(r: dict) -> str:
    if r["done"]:
        return f"✅ ~~{r['text']} · {r['meta']}~~"
    if r.get("url"):  # <> 로 감싸 링크 미리보기 박스가 안 붙게
        return f"⬜ **[{r['text']}](<{r['url']}>)** · {r['meta']}"
    return f"⬜ **{r['text']}** · {r['meta']}"


def _group_box(group: dict, inline: bool) -> dict:
    """미션 묶음 하나 = 색 띠가 있는 상자. inline 이면 줄마다 오른쪽에 버튼, 아니면 버튼을 아래에 모은다"""
    parts, lines, later = [], [f"### {group['title']}  {group['done']}/{group['total']}"], []
    for r in group["rows"]:
        if r.get("button") and inline:
            if lines:
                parts.append(_text("\n".join(lines)))
                lines = []
            parts.append({"type": 9, "components": [_text(_mission_row(r))], "accessory": _button(r["button"])})
            continue
        if r.get("button"):
            later.append(_button({**r["button"], "label": f"{r['button']['label']} · {r['text']}"[:40]}))
        lines.append(_mission_row(r))
    if lines:
        parts.append(_text("\n".join(lines)))
    parts += [{"type": 1, "components": later[i:i + 5]} for i in range(0, len(later), 5)]
    return {"type": 17, "accent_color": GROUP_COLORS[group["id"]], "components": parts}


def mission_message(view: dict) -> dict:
    """채널 무관 미션 카드 -> 디스코드 메시지: 진행 상황 / 공통 미션 상자 / 직무 미션 상자 / 공부하러 가기"""
    head = (f"## {view['title']}\n<@{view['mention']}>  `{view['progress_bar']}` **{view['done']}/{view['total']}**"
            f" · ⏰ {view['time_left']}" + (f" · 🔥 {view['streak']}일 연속 중" if view.get("streak", 0) >= 1 else ""))
    if view["empty"]:
        head += f"\n\n{view['empty']}"
    tail = [_text("\n".join([*(view.get("notes") or []), f"-# {view['footer']}"]))]
    if view.get("study"):  # 미션과 섞이지 않게 상자 밖에 따로 둔다. 누르면 나만 보이는 자료 화면이 열린다
        tail.append({"type": 1, "components": [{**_button({"custom_id": view["study"], "label": "공부하러 가기"}, style=2),
                                                "emoji": {"name": "📚"}}]})
    # 항목이 많아 부품 한도를 넘으면 직무 미션부터 버튼을 상자 아래로 모은다
    for compact in ((), ("job",), ("job", "common")):
        comps = [_text(head), *[_group_box(g, g["id"] not in compact) for g in view["groups"]], *tail]
        if sum(1 for _ in _walk(comps)) <= MAX_COMPONENTS:
            break
    return {"flags": COMPONENTS_V2, "components": comps,
            "allowed_mentions": {"users": [view["mention"]]}}  # 등록한 사용자만 멘션


def proof_modal(kind: str) -> dict:
    """미션의 [인증] 버튼 -> 입력 창. 사진 인증은 사진 올리기 칸, 스크랩은 링크와 요약"""
    from core.proof import KINDS, MIN_SUMMARY_CHARS, PHOTO_KINDS
    k = KINDS[kind]
    if kind in PHOTO_KINDS:
        hint = {"wake": "지금 시각이 보이는 시계나 잠금화면", "apply": "지원 완료 화면", "exercise": "운동 기록이나 운동 중인 사진",
                "cert": "문제집·노트·강의 화면"}.get(kind, "인증 사진")
        comps = [{"type": 18, "label": "사진", "description": f"{hint} (큰 사진도 그대로 올리면 돼요)",
                  "component": {"type": 19, "custom_id": "photo", "min_values": 1, "max_values": 1, "required": True}}]
    else:
        comps = [{"type": 18, "label": "기사·블로그 링크",
                  "component": {"type": 4, "custom_id": "link", "style": 1, "required": True, "max_length": 500,
                                "placeholder": "https://"}},
                 {"type": 18, "label": "내 요약", "description": f"{MIN_SUMMARY_CHARS}자 이상, 3문장 정도",
                  "component": {"type": 4, "custom_id": "summary", "style": 2, "required": True,
                                "min_length": MIN_SUMMARY_CHARS, "max_length": 1500}}]
    return {"type": 9, "data": {"custom_id": f"proof:{kind}", "title": f"{k['emoji']} {k['label']} 인증", "components": comps}}


def onboarding_message(view: dict) -> dict:
    """/시작 체크리스트 (나만 보이는 메시지 + 메뉴·버튼). 큰 분류 -> 직무 2단계 선택"""
    lines = [f"## {view['title']}"]
    if view.get("note"):
        lines += [view["note"], ""]
    for i, s in enumerate(view["steps"], 1):
        mark = "✅" if s["done"] else "⬜"
        lines.append(f"{mark} **{i}. {s['title']}** · {s['detail']}")
    lines.append(f"-# {view['footer']}")

    rows = [{"type": 1, "components": [{
        "type": 3, "custom_id": "onb:family", "placeholder": "큰 분류 고르기",
        "options": [{"label": f["label"], "value": f["value"], "emoji": {"name": f["emoji"]},
                     "default": view.get("family") == f["value"]} for f in view["families"]],
    }]}]
    if view.get("jobs"):
        rows.append({"type": 1, "components": [{
            "type": 3, "custom_id": "onb:job", "placeholder": "직무 고르기",
            "options": [{"label": j["label"], "value": j["value"], "default": view.get("job") == j["value"]}
                        for j in view["jobs"]],
        }]})
    buttons = []
    if view.get("needs_boj") or view.get("registered"):
        buttons.append({"type": 2, "style": 2 if view["registered"] else 1, "custom_id": "onb:boj",
                        "label": "백준 아이디 바꾸기" if view["registered"] else "백준 아이디 입력",
                        "emoji": {"name": "🧮"}})
    if view.get("has_user"):
        if view.get("algorithm"):
            buttons.append({"type": 2, "style": 2, "custom_id": "onb:github", "label": "깃허브", "emoji": {"name": "🐙"}})
        buttons += [{"type": 2, "style": 2, "custom_id": "onb:notion", "label": "노션", "emoji": {"name": "📒"}},
                    {"type": 2, "style": 2, "custom_id": "onb:mail", "label": "지메일", "emoji": {"name": "📧"}}]
    buttons.append({"type": 2, "style": 2, "custom_id": "onb:refresh", "label": "새로고침", "emoji": {"name": "🔄"}})
    rows.append({"type": 1, "components": buttons[:5]})
    if view.get("has_user"):
        rows.append({"type": 1, "components": [
            {"type": 2, "style": 3 if view.get("solo") else 2, "custom_id": "onb:solo",
             "label": "혼자 하기: 켜짐 (DM으로 미션)" if view.get("solo") else "혼자 하기 (스터디 없이 DM으로 미션)",
             "emoji": {"name": "📩"}}]})
    return {"content": "\n".join(lines), "components": rows, "flags": 64, "allowed_mentions": {"parse": []}}


def onboarding_boj_modal() -> dict:
    return {"type": 9, "data": {"custom_id": "onb:boj", "title": "백준 아이디", "components": [
        {"type": 1, "components": [{"type": 4, "custom_id": "boj", "label": "백준 아이디", "style": 1,
                                    "required": True, "max_length": 40, "placeholder": "예: annhj316"}]},
        {"type": 1, "components": [{"type": 4, "custom_id": "tier", "label": "기준 티어 (비우면 solved.ac 기준)",
                                    "style": 1, "required": False, "max_length": 10, "placeholder": "예: 실버2, G5"}]},
    ]}}


def remind_message(view: dict) -> dict:
    """밤 리마인드 (A안: 짧은 알림). 남은 문제만 링크로"""
    lines = [f"⏰ <@{view['mention']}> 오늘 미션 **{view['left']}개**가 남았어요 · 마감까지 {view['hours_left']}시간"]
    lines += [f"⬜ [{r['text']}](<{r['url']}>) · {r['meta']}" if r.get("url") else f"⬜ {r['text']} · {r['meta']}"
              for r in view["rows"]]
    return {"content": "\n".join(lines), "allowed_mentions": {"users": [view["mention"]]}}


def summary_message(view: dict) -> dict:
    """자정 판정 결과 (한 메시지에 전원). 멘션 핑 없이 이름만 보이게"""
    lines = [f"## {view['title']}", f"성공 **{view['success']}/{view['total']}**명", ""]
    for r in view["rows"]:
        if r["result"] == "success":
            streak = f" · 🔥 {r['streak']}일 연속" if r["streak"] >= 2 else ""
            lines.append(f"✅ <@{r['discordId']}> {r['done']}/{r['total']}{streak}")
        else:
            lines.append(f"❌ <@{r['discordId']}> {r['done']}/{r['total']}")
    lines.append("-# 오늘 미션은 아침 8시에 와요")
    return {"content": "\n".join(lines), "allowed_mentions": {"users": []}}


def grade_message(view: dict) -> str:
    """면접 답변 채점 결과 (본인에게만 보이는 답장)"""
    if view.get("note"):
        return f"⚠️ {view['note']}"
    mark = ("✅ **통과!** 오늘 미션에 체크했어요" if view["passed"]
            else "🔁 **아쉬워요.** 보완해서 미션의 답변 버튼(또는 `/면접답변`)으로 다시 제출해 주세요."
                 "\n-# 오늘 통과하지 못하면 3일 뒤 미션에 이 질문이 다시 나와요")
    lines = [f"{view['label']} · **{view['question']}**", f"## {view['score']}점", mark, ""]
    if view.get("good"):
        lines.append(f"👍 {view['good']}")
    lines += [f"➕ {m}" for m in view.get("missing", [])]
    if view.get("model_answer"):
        lines += ["", f"📝 **답변 예시**\n{view['model_answer']}"]
    if view.get("followup"):
        lines += ["", f"🎤 **꼬리 질문**: {view['followup']}"]
    return "\n".join(lines)[:1990]


EMBED_TOTAL = 5800  # 디스코드 한도: 메시지 하나의 임베드 글자 합계 6000


def study_message(materials: list[dict]) -> dict:
    """[공부하러 가기] 결과 (본인에게만). 링크가 길어서 질문마다 임베드 하나로 나눈다"""
    from core.interview import TRACKS
    esc = lambda t: t.replace("[", "(").replace("]", ")")  # noqa: E731
    embeds, total = [], 0
    for m in materials[:10]:  # 임베드는 메시지당 10개까지
        title = f"{TRACKS[m['track']]['emoji']} {m['title']}"[:250]
        if m.get("lounge"):  # 라운지 자료 글의 그 질문이 있는 메시지로 바로 이동
            lounge = m["lounge"]
            text = f"📚 [개발 라운지에서 읽기 · {lounge['category']}]({lounge['url']})"
            embeds.append({"title": title, "description": text, "color": 0x5865F2})
            total += len(title) + len(text)
            continue
        lines = [f"- [{esc(d['name'])[:80]}]({d['url']})" + (f" · '{esc(d['heading'])[:80]}' 부분" if d["heading"] else "")
                 for d in m["docs"]] or ["-# 찾아 둔 글이 없는 주제예요. 검색으로 찾아보세요"]
        lines.append(f"- 🔎 [구글에서 더 찾기]({m['search']})")
        while len(lines) > 1 and total + len(title) + len("\n".join(lines)) > EMBED_TOTAL:
            lines.pop(-2)  # 넘치면 글부터 줄이고 검색 링크는 남긴다
        text = "\n".join(lines)
        if total + len(title) + len(text) > EMBED_TOTAL:
            break
        embeds.append({"title": title, "description": text, "color": 0x5865F2})
        total += len(title) + len(text)
    return {"content": "## 📚 공부하러 가기\n읽고 나서 미션 메시지의 답변하기 버튼을 눌러 주세요.\n"
                       "-# 공개 저장소에서 찾은 글이라 질문과 조금 다를 수 있어요. 노션 링크는 열람 권한이 있어야 열려요",
            "embeds": embeds, "allowed_mentions": {"parse": []}}


def explain_menu(discord_id: str, qid: int, keys: list[str]) -> list[dict]:
    """채점 결과에 붙는 '해설 보기' 메뉴. 핵심 하나를 고르면 그 핵심만 해설한다"""
    return [{"type": 1, "components": [{
        "type": 3, "custom_id": f"ex:{discord_id}:{qid}", "placeholder": "📖 해설 보기: 궁금한 핵심을 고르세요",
        "options": [{"label": k if len(k) <= 100 else k[:99] + "…", "value": str(i)}
                    for i, k in enumerate(keys[:25])]}]}]


def explain_message(view: dict) -> dict:
    """핵심 해설 (본인에게만). 해설이 있으면 인용·출처 링크·MIT 고지를 항상 함께 보여 준다"""
    if view.get("note"):
        text = f"⚠️ {view['note']}"
    elif not view["ok"]:
        why = ("찾아 둔 자료에 이 핵심을 직접 설명하는 내용이 부족해서" if view["reason"] == "insufficient"
               else "해설의 근거 문장을 자료에서 확인하지 못해서")
        text = f"📖 **{view['key']}**\n\n{why} 해설을 만들지 않았어요."
    else:
        cut = lambda t, n: t if len(t) <= n else t[:n - 1] + "…"  # noqa: E731
        lic = view["license"]
        title = view["title"].replace("[", "(").replace("]", ")")
        text = "\n".join([
            f"📖 **{view['key']}**", "", cut(view["explanation"], 700), "",
            f"> {cut(view['quote'], 300)}", "",
            f"🔗 출처: [{cut(title, 120)}](<{view['url']}>)",
            f"-# {lic['name']} · {lic['copyright']} · [고지 전문](<{lic['url']}>)",
            "-# AI가 위 자료를 근거로 쓴 해설이에요. 틀릴 수 있으니 출처를 함께 확인해 주세요"])
    return {"content": text, "allowed_mentions": {"parse": []}}


def interview_modal(track: str, label: str, question: str | None, index: int | None = None) -> dict:
    """답변 입력 창. 위쪽에 질문 전체를 글로 보여 주고(Text Display), 아래에 답변 칸(Label + 여러 줄 입력).
    index 가 있으면 미션의 그 질문을 채점한다 (같은 종류가 여러 개일 때)"""
    comps = []
    if question:
        comps.append({"type": 10, "content": f"**{label}**\n{question}"[:3900]})
    comps.append({"type": 18, "label": "내 답변",
                  "description": "면접에서 말하듯이: 결론 → 이유 → 예시 (30자 이상)",
                  "component": {"type": 4, "custom_id": "answer", "style": 2, "min_length": 30, "max_length": 2000,
                                "required": True,
                                "placeholder": "결론부터 말하고, 이유와 경험·예시를 붙여 보세요"}})
    if not question:
        comps.insert(0, {"type": 10, "content": f"**{label}** · 오늘의 질문은 미션 메시지에서 확인하세요"})
    return {"type": 9, "data": {"custom_id": f"interview:{track}" + (f":{index}" if index is not None else ""),
                                "title": f"{label} 답변"[:45], "components": comps}}


def modal_values(data: dict) -> dict:
    """입력 창 제출값. 예전 모양(ActionRow 안의 입력)과 새 모양(Label 안의 입력) 모두 읽는다"""
    out = {}
    for c in data.get("components", []):
        inner = c.get("components") or ([c["component"]] if c.get("component") else [])
        for x in inner:
            if x.get("custom_id"):
                out[x["custom_id"]] = x.get("values", []) if x.get("type") == 19 else x.get("value", "")  # 19: 파일 ID 목록
    return out


def alert_message(discord_id: str, text: str) -> dict:
    """짧은 알림 (A안: 한 줄 알림)"""
    return {"content": text.replace("{mention}", f"<@{discord_id}>"), "allowed_mentions": {"users": [discord_id]}}


def review_message(view: dict) -> dict:
    """코드 리뷰 (A안 알림 모양). 풀이 힌트는 스포일러, 개선 코드는 스포일러 첨부 파일.
    반환: 디스코드 payload. 첨부 파일이 있으면 "_file" 키에 담아 둔다 (post 가 떼어 내 보낸다)"""
    if view["note"]:
        return {"content": f"{view['title']} · <@{view['mention']}>\n-# {view['note']}",
                "allowed_mentions": {"users": []}}
    from core.review import score_emoji
    head = f"{view['title']} · <@{view['mention']}> — {score_emoji(view['score'])} **{view['score']}점**"
    body = "\n".join(view["lines"])
    tail = "-# 👆 위 회색 칸을 누르면 리뷰가 보여요 (풀이 힌트라 가려 뒀어요)"
    if view["file"]:
        tail += " · 개선 코드는 첨부 파일을 누르세요"
    content = f"{head}\n-# {view['breakdown']}\n||{body}||\n{tail}"
    payload = {"content": content[:1990], "allowed_mentions": {"users": []}}  # 리뷰는 멘션 핑 없이
    if view["file"]:
        payload["_file"] = view["file"]
    return payload


def _send(url: str, method: str, payload: dict) -> dict | None:
    req = urllib.request.Request(
        url, data=json.dumps(payload, ensure_ascii=False).encode(), method=method,
        headers={"Content-Type": "application/json", "User-Agent": UA},
    )
    with urllib.request.urlopen(req, timeout=10) as res:
        body = res.read()
    return json.loads(body) if body else None


def _send_with_file(url: str, payload: dict, file: dict) -> dict:
    """multipart/form-data 로 메시지 + 파일 1개 전송"""
    boundary = "----dsb" + uuid.uuid4().hex
    parts = [
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"payload_json\"\r\n"
        f"Content-Type: application/json\r\n\r\n".encode()
        + json.dumps({**payload, "attachments": [{"id": 0, "filename": file["name"]}]}, ensure_ascii=False).encode()
        + b"\r\n",
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"files[0]\"; filename=\"{file['name']}\"\r\n"
        f"Content-Type: text/plain; charset=utf-8\r\n\r\n".encode()
        + file["content"].encode() + b"\r\n",
        f"--{boundary}--\r\n".encode(),
    ]
    req = urllib.request.Request(
        url, data=b"".join(parts), method="POST",
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}", "User-Agent": UA},
    )
    with urllib.request.urlopen(req, timeout=15) as res:
        return json.loads(res.read())


def _split_thread(target: str) -> tuple[str, str]:
    """'<웹후크>#thread=<스레드 ID>' (내 미션방) -> (웹후크, '&thread_id=..') . 스레드가 아니면 (그대로, '')"""
    if "#thread=" in target:
        base, tid = target.split("#thread=", 1)
        return base, f"&thread_id={tid}"
    return target, ""


def _components_for(webhook_url: str, payload: dict) -> tuple[dict, str]:
    """버튼은 봇이 만든 웹후크(스터디 채널)에서만 동작하고 with_components=true 가 있어야 한다.
    사람이 만든 기본 웹후크(DISCORD_WEBHOOK_URL)에는 버튼을 빼고 보낸다 (그땐 /면접답변을 쓴다)"""
    if "components" not in payload:
        return payload, ""
    if webhook_url == os.environ.get("DISCORD_WEBHOOK_URL"):
        plain = {k: v for k, v in payload.items() if k not in ("components", "flags")}
        return {**plain, "content": message_text(payload)[:1990]}, ""
    return payload, "&with_components=true"


def _dm_post(target: str, payload: dict, file: dict | None) -> str:
    """'dm:<디스코드 사용자 ID>' 대상: 봇 토큰으로 DM 채널에 보낸다 (혼자 하기)"""
    from channels.discord_bot import BotClient
    bot = BotClient()
    channel = bot.dm_channel(target[3:])
    files = None
    if file:
        payload = {**payload, "attachments": [{"id": 0, "filename": file["name"]}]}
        files = [(file["name"], file["content"].encode(), "text/plain")]
    return bot._req("POST", f"/channels/{channel}/messages", payload, files=files)["id"]


def post(webhook_url: str, payload: dict) -> str:
    """채널에 보내고 메시지 ID를 돌려준다 (나중에 같은 메시지를 고치기 위해).
    webhook_url 이 'dm:<사용자 ID>' 이면 그 사람에게 DM으로 보낸다"""
    payload = dict(payload)
    file = payload.pop("_file", None)
    if webhook_url.startswith("dm:"):
        return _dm_post(webhook_url, payload, file)
    webhook_url, tq = _split_thread(webhook_url)
    if file:
        return _send_with_file(f"{webhook_url}?wait=true{tq}", payload, file)["id"]
    payload, q = _components_for(webhook_url, payload)
    return _send(f"{webhook_url}?wait=true{tq}{q}", "POST", payload)["id"]


def edit(webhook_url: str, message_id: str, payload: dict) -> None:
    if payload.get("flags", 0) & COMPONENTS_V2 and webhook_url != os.environ.get("DISCORD_WEBHOOK_URL"):
        payload = {**payload, "content": None}  # 예전 모양(content)으로 보낸 메시지는 비워야 새 모양으로 바뀐다
    if webhook_url.startswith("dm:"):
        from channels.discord_bot import BotClient
        bot = BotClient()
        bot.edit_message(bot.dm_channel(webhook_url[3:]), message_id, payload)
        return
    webhook_url, tq = _split_thread(webhook_url)
    payload, q = _components_for(webhook_url, payload)
    _send(f"{webhook_url}/messages/{message_id}" + (f"?{(tq + q)[1:]}" if tq + q else ""), "PATCH", payload)


def settings_message(view: dict) -> dict:
    """/설정 패널 (나만 보임). view: core.settings.effective 결과 + solo"""
    from core.settings import COUNT_LABELS, COUNT_LIMITS, HABITS
    c, mins = view["counts"], view["minimums"]

    def label(k):
        return f"{COUNT_LABELS[k]} {c[k]}" + (f" (스터디 최소 {mins[k]})" if k in mins else "")
    lines = ["## ⚙️ 내 미션 설정",
             "**공부** · " + " · ".join(label(k) for k in COUNT_LIMITS),
             "**습관** · " + (" · ".join(f"{HABITS[h]['emoji']} {HABITS[h]['label']}" for h in view["habits"]) or "없음")
             + f" · 기상 {view['wakeTime']}",
             "**받는 곳** · " + ("📩 DM" if view.get("solo") else "🗂️ 내 미션방 (스터디 참여 중이면 스터디 채널)"
                                 if view.get("room") else "스터디 채널"),
             "-# 바꾼 설정은 다음 날 아침 미션부터 적용돼요. 켜 둔 항목은 모두 자정 판정에 들어가요."]
    rows = [
        {"type": 1, "components": [{"type": 3, "custom_id": "set:algo", "placeholder": "알고리즘 문제 수",
                                    "options": [{"label": f"알고리즘 {n}문제", "value": str(n), "default": c["algo"] == n}
                                                for n in range(0, COUNT_LIMITS["algo"] + 1)]}]},
        {"type": 1, "components": [{"type": 3, "custom_id": "set:sql", "placeholder": "SQL 문제 수 (깃허브 연결 시)",
                                    "options": [{"label": f"SQL {n}문제", "value": str(n), "default": c["sql"] == n}
                                                for n in range(0, COUNT_LIMITS["sql"] + 1)]}]},
        {"type": 1, "components": [{"type": 3, "custom_id": "set:habits", "placeholder": "기본 습관 (모두 끄기 가능)",
                                    "min_values": 0, "max_values": len(HABITS),
                                    "options": [{"label": v["label"], "value": k, "emoji": {"name": v["emoji"]},
                                                 "default": k in view["habits"]} for k, v in HABITS.items()]}]},
        {"type": 1, "components": [
            {"type": 2, "style": 1, "custom_id": "set:more", "label": "면접 개수 · 기상 시각", "emoji": {"name": "🎤"}},
            {"type": 2, "style": 3 if view.get("solo") else 2, "custom_id": "set:solo",
             "label": "DM으로 받기: 켜짐" if view.get("solo") else "DM으로 받기: 꺼짐", "emoji": {"name": "📩"}},
            {"type": 2, "style": 2, "custom_id": "set:refresh", "label": "새로고침", "emoji": {"name": "🔄"}},
        ]},
    ]
    return {"content": "\n".join(lines), "components": rows, "flags": 64, "allowed_mentions": {"parse": []}}


def settings_modal(view: dict) -> dict:
    from core.settings import COUNT_LIMITS
    c = view["counts"]

    def field(cid, label, value, max_length=2):
        return {"type": 1, "components": [{"type": 4, "custom_id": cid, "label": label, "style": 1, "required": True,
                                           "max_length": max_length, "value": str(value)}]}
    return {"type": 9, "data": {"custom_id": "set:numbers", "title": "면접 개수 · 기상 시각", "components": [
        field("personality", f"인성 면접 (0~{COUNT_LIMITS['personality']})", c["personality"]),
        field("cs_basic", f"CS 기본 (0~{COUNT_LIMITS['cs_basic']})", c["cs_basic"]),
        field("cs_advanced", f"CS 심화 (0~{COUNT_LIMITS['cs_advanced']})", c["cs_advanced"]),
        field("job", f"직무 면접 (0~{COUNT_LIMITS['job']})", c["job"]),
        field("wake", "기상 목표 시각 (HH:MM)", view["wakeTime"], max_length=5),
    ]}}
