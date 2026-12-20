"""커뮤니티 허브 방식 (디스코드 서버 하나에 스터디 여러 개). 디스코드 전용 흐름.

/허브설정 -> 📌 작심삼백일 카테고리에 시작 채널(고정 메시지·버튼), 스터디 모집 포럼, 인증 포럼을 만든다.
스터디 개설 -> 모집 포럼 글(직무 분류·종류·상태 태그 + 참여 버튼)
참여 -> 인원이 차거나 개설자가 시작하면 직무 분류 카테고리에 비공개 채널 + 미션용 웹훅을 만든다.
"""

import datetime as dt
import re

from channels.discord_bot import (CATEGORY, FORUM, SEND_IN_THREADS, SEND_MESSAGES, TEXT, VIEW_CHANNEL, BOT_ALLOW,
                                  private_overwrites)
from core.jobs import FAMILIES, JOBS, KINDS, job_label
from core.proof import KINDS as PROOF_KINDS

STATUS = {"recruiting": ("모집중", "🟢"), "active": ("진행중", "🔵"), "ended": ("종료", "⚫")}
NO_MENTIONS = {"parse": []}


def hub_message() -> dict:
    return {
        "content": ("## 🚀 작심삼백일\n공부했다는 말 대신, **봇이 확인한 증거**가 쌓이는 취준 스터디예요.\n"
                    "1. **시작하기**: 직무를 고르면 직무에 맞는 미션이 정해져요\n"
                    "2. **스터디 찾기·개설**: 같은 직무끼리 모여요. 인원이 차면 비공개 채널이 자동으로 생겨요\n"
                    "3. **매일**: 아침 8시 미션 → 풀면 자동 체크 → 자정 결과\n"
                    "-# 인증은 `/인증`으로 올리면 AI가 확인한 뒤 ✅-인증 포럼에 올라가요. 1일1지원은 지원 완료 메일로 자동 인증돼요."),
        "components": [{"type": 1, "components": [
            {"type": 2, "style": 1, "custom_id": "hub:start", "label": "시작하기", "emoji": {"name": "🚀"}},
            {"type": 2, "style": 3, "custom_id": "hub:find", "label": "스터디 찾기", "emoji": {"name": "🔍"}},
            {"type": 2, "style": 2, "custom_id": "hub:create", "label": "스터디 개설", "emoji": {"name": "📚"}},
            {"type": 2, "style": 2, "custom_id": "hub:verify", "label": "오늘 인증", "emoji": {"name": "✅"}},
        ]}],
        "allowed_mentions": NO_MENTIONS,
    }


def _tag(name: str, emoji: str) -> dict:
    return {"name": name[:20], "emoji_name": emoji}


def recruit_tags() -> list[dict]:
    return ([_tag(f["label"], f["emoji"]) for f in FAMILIES.values()] +
            [_tag(k["label"], k["emoji"]) for k in KINDS.values()] +
            [_tag(label, emoji) for label, emoji in STATUS.values()])


def verify_tags() -> list[dict]:
    return [_tag(k["label"], k["emoji"]) for k in PROOF_KINDS.values()]


def _tag_ids(channel: dict) -> dict:
    return {t["name"]: t["id"] for t in channel.get("available_tags", [])}


def setup_hub(bot, repo, guild_id: str, bot_id: str) -> tuple[dict, bool]:
    """(설정, 새로 만들었는지). 이미 있으면 그대로 돌려준다"""
    cfg = repo.get_guild_config(guild_id)
    if cfg and cfg.get("startChannelId"):
        return cfg, False
    read_only = [{"id": guild_id, "type": 0, "allow": str(VIEW_CHANNEL | SEND_IN_THREADS), "deny": str(SEND_MESSAGES)},
                 {"id": bot_id, "type": 1, "allow": str(BOT_ALLOW), "deny": "0"}]
    cat = bot.create_channel(guild_id, "📌 작심삼백일", CATEGORY)
    start = bot.create_channel(guild_id, "🚀-시작하기", TEXT, cat["id"], read_only, topic="작심삼백일 시작·스터디 찾기·인증")
    msg = bot.send(start["id"], hub_message())
    try:
        bot.pin(start["id"], msg["id"])
    except Exception as e:  # 고정은 실패해도 허브는 동작한다
        print({"level": "warn", "pin": repr(e)})
    recruit = bot.create_channel(guild_id, "📋-스터디-모집", FORUM, cat["id"], read_only,
                                 topic="스터디 개설은 🚀-시작하기의 버튼으로 (댓글로 질문 가능)", tags=recruit_tags())
    verify = bot.create_channel(guild_id, "✅-인증", FORUM, cat["id"], read_only,
                                topic="봇이 확인한 인증만 올라와요 (/인증)", tags=verify_tags())
    rt, vt = _tag_ids(recruit), _tag_ids(verify)
    cfg = {
        "categoryId": cat["id"], "startChannelId": start["id"], "hubMessageId": msg["id"],
        "recruitForumId": recruit["id"], "verifyForumId": verify["id"],
        "recruitTags": {**{f"family:{k}": rt.get(v["label"]) for k, v in FAMILIES.items()},
                        **{f"kind:{k}": rt.get(v["label"]) for k, v in KINDS.items()},
                        **{f"status:{k}": rt.get(v[0]) for k, v in STATUS.items()}},
        "verifyTags": {k: vt.get(v["label"]) for k, v in PROOF_KINDS.items()},
        "familyCategories": {},
    }
    repo.save_guild_config(guild_id, cfg)
    return cfg, True


# ── 모집 ──
def recruit_post(study: dict, members: int) -> dict:
    open_ = study.get("status") == "recruiting"
    status = STATUS.get(study.get("status"), STATUS["recruiting"])
    lines = [f"## {study['name']}",
             f"{status[1]} **{status[0]}** · {job_label(study['job'])} · {KINDS[study['kind']]['emoji']} {KINDS[study['kind']]['label']}",
             f"👥 {members}/{study.get('capacity', '-')}명 · 🗓️ {study.get('period') or '협의'} · 📍 {study.get('mode') or '온라인'}"]
    if study.get("intro"):
        lines += ["", study["intro"][:1000]]
    lines.append("-# 참여하기를 누르면 바로 참여돼요. 인원이 차거나 개설자가 시작하면 비공개 스터디 채널이 생겨요.")
    return {"content": "\n".join(lines), "allowed_mentions": NO_MENTIONS, "components": [{"type": 1, "components": [
        {"type": 2, "style": 3, "custom_id": f"hub:join:{study['studyId']}", "label": "참여하기",
         "emoji": {"name": "🙋"}, "disabled": not open_},
        {"type": 2, "style": 1, "custom_id": f"hub:go:{study['studyId']}", "label": "시작하기 (개설자)",
         "emoji": {"name": "▶️"}, "disabled": not open_},
    ]}]}


def create_recruit(bot, repo, cfg: dict, guild_id: str, owner_id: str, fields: dict) -> dict:
    """fields: name, job, kind, capacity, period, mode, intro"""
    family = JOBS[fields["job"]]["family"]
    study = repo.create_hub_study(guild_id, owner_id, {**fields, "family": family})
    tags = [cfg["recruitTags"].get(k) for k in (f"family:{family}", f"kind:{fields['kind']}", "status:recruiting")]
    post = bot.start_forum_post(cfg["recruitForumId"],
                                f"[{JOBS[fields['job']]['label']}·{KINDS[fields['kind']]['label']}] {fields['name']}",
                                recruit_post(study, 1), [t for t in tags if t])
    repo.update_study(study["studyId"], forumPostId=post["id"])
    study["forumPostId"] = post["id"]
    return study


def refresh_post(bot, repo, study: dict) -> None:
    if study.get("forumPostId"):
        bot.edit_message(study["forumPostId"], study["forumPostId"],
                         recruit_post(study, len(repo.list_members(study["studyId"]))))


def join(bot, repo, cfg: dict, study_id: str, user_id: str, bot_id: str) -> str:
    status = repo.join_hub_study(study_id, user_id)
    study = repo.get_study(study_id)
    if status == "joined":
        if len(repo.list_members(study_id)) >= int(study.get("capacity") or 99):
            ok, msg = start(bot, repo, cfg, study_id, None, bot_id)
            return f"🙋 참여했어요! 인원이 다 차서 스터디를 시작했어요 → {msg}" if ok else "🙋 참여했어요!"
        refresh_post(bot, repo, study)
        return f"🙋 **{study['name']}**에 참여했어요. 인원이 차면 비공개 채널이 생기고 알려 드릴게요."
    return {"already": "이미 참여한 스터디예요.", "full": "인원이 다 찼어요.",
            "closed": "모집이 끝난 스터디예요."}[status]


def channel_name(study: dict) -> str:
    base = f"{JOBS[study['job']]['label']}-{KINDS[study['kind']]['label']}-{study['name']}"
    return re.sub(r"[\s·/]+", "-", base).strip("-").lower()[:90]


def start(bot, repo, cfg: dict, study_id: str, by_user: str | None, bot_id: str) -> tuple[bool, str]:
    study = repo.get_study(study_id)
    if not study or study.get("status") != "recruiting":
        return False, "이미 시작했거나 끝난 스터디예요."
    if by_user and by_user != study.get("ownerId"):
        return False, "스터디 시작은 개설자만 할 수 있어요."
    guild_id, family = study["guildId"], study["family"]
    members = repo.list_members(study_id)
    discord_ids = [p["discordId"] for p in (repo.get_profile(m["userId"]) for m in members) if p and p.get("discordId")]

    cats = dict(cfg.get("familyCategories") or {})
    if not cats.get(family):
        f = FAMILIES[family]
        cats[family] = bot.create_channel(guild_id, f"{f['emoji']} {f['label']} 스터디", CATEGORY)["id"]
        cfg["familyCategories"] = cats
        repo.save_guild_config(guild_id, {k: v for k, v in cfg.items() if k not in ("PK", "SK", "guildId", "updatedAt")})
    ch = bot.create_channel(guild_id, channel_name(study), TEXT, cats[family],
                            private_overwrites(guild_id, bot_id, discord_ids),
                            topic=f"{job_label(study['job'])} · {KINDS[study['kind']]['label']} 스터디 (작심삼백일)")
    hook = bot.create_webhook(ch["id"])
    now = dt.datetime.now(dt.timezone.utc).isoformat()
    repo.update_study(study_id, status="active", channelId=ch["id"], webhookUrl=hook, startedAt=now)
    repo.close_recruit(guild_id, family, study_id)
    for m in members:
        repo.set_primary_study(m["userId"], study_id)
    bot.send(ch["id"], {"content": " ".join(f"<@{d}>" for d in discord_ids) +
                        f"\n## 🎉 {study['name']} 시작!\n내일 아침 8시부터 이 채널로 각자의 미션이 와요. "
                        "자정에 결과가 정리되고, 7일 동안 아무도 활동하지 않으면 경고 후 정리돼요.\n"
                        "-# 규칙(필수 미션, 벌금 기준)은 스터디장이 `/스터디`로 정할 수 있어요.",
                        "allowed_mentions": {"users": discord_ids}})
    study = repo.get_study(study_id)
    try:
        tags = [cfg["recruitTags"].get(k) for k in (f"family:{family}", f"kind:{study['kind']}", "status:active")]
        bot.edit_channel(study["forumPostId"], applied_tags=[t for t in tags if t])
        refresh_post(bot, repo, study)
    except Exception as e:  # 모집글 갱신 실패는 스터디 시작에 영향 없음
        print({"level": "warn", "recruit_post": repr(e)})
    return True, f"<#{ch['id']}>"


def find_message(repo, guild_id: str, family: str, user_id: str | None) -> dict:
    studies = repo.list_recruiting(guild_id, family)[:5]
    f = FAMILIES[family]
    lines = [f"## 🔍 {f['emoji']} {f['label']} 스터디 (모집 중)"]
    buttons = []
    for s in studies:
        n = len(repo.list_members(s["studyId"]))
        lines.append(f"- **{s['name']}** · {JOBS[s['job']]['label']} · {KINDS[s['kind']]['label']} · "
                     f"{n}/{s.get('capacity', '-')}명" + (f" · <#{s['forumPostId']}>" if s.get("forumPostId") else ""))
        buttons.append({"type": 2, "style": 3, "custom_id": f"hub:join:{s['studyId']}",
                        "label": f"참여: {s['name']}"[:80]})
    if not studies:
        lines.append("아직 모집 중인 스터디가 없어요. **스터디 개설**로 첫 스터디를 열어 보세요!")
    rows = [{"type": 1, "components": [{"type": 3, "custom_id": "hub:findf", "placeholder": "다른 분야 보기",
                                        "options": [{"label": v["label"], "value": k, "emoji": {"name": v["emoji"]},
                                                     "default": k == family} for k, v in FAMILIES.items()]}]}]
    if buttons:
        rows.append({"type": 1, "components": buttons})
    return {"content": "\n".join(lines), "components": rows, "flags": 64, "allowed_mentions": NO_MENTIONS}


def create_menu(job: str) -> dict:
    """스터디 개설 1단계: 종류 고르기 (직무는 프로필 직무, 다른 직무로 열려면 /시작에서 바꾼다)"""
    return {"content": f"📚 **스터디 개설** · 직무: {job_label(job)}\n어떤 스터디인가요? 고르면 이름·인원을 묻는 창이 열려요.",
            "flags": 64, "components": [{"type": 1, "components": [{
                "type": 3, "custom_id": f"hub:kind:{job}", "placeholder": "스터디 종류",
                "options": [{"label": v["label"], "value": k, "emoji": {"name": v["emoji"]}} for k, v in KINDS.items()]}]}]}


def create_modal(job: str, kind: str) -> dict:
    def field(cid, label, style=1, required=True, max_length=60, placeholder=""):
        return {"type": 1, "components": [{"type": 4, "custom_id": cid, "label": label, "style": style,
                                           "required": required, "max_length": max_length, "placeholder": placeholder}]}
    return {"type": 9, "data": {"custom_id": f"hub:new:{job}:{kind}", "title": f"{KINDS[kind]['label']} 스터디 개설", "components": [
        field("name", "스터디 이름", placeholder="예: 백엔드 면접 뿌시기"),
        field("capacity", "인원 (본인 포함, 2~10)", max_length=2, placeholder="4"),
        field("period", "기간", required=False, max_length=40, placeholder="예: 4주, 1월 한 달"),
        field("mode", "진행 방식", required=False, max_length=40, placeholder="예: 온라인(디코) 주 2회"),
        field("intro", "소개 · 규칙", style=2, required=False, max_length=800, placeholder="목표, 진행 방식, 벌금 규칙 등"),
    ]}}


def post_verify(bot, cfg: dict, kind: str, discord_id: str, text: str, file=None) -> str | None:
    """인증 포럼에 글을 올리고 스레드 ID를 돌려준다. 허브가 아니면 None"""
    if not cfg or not cfg.get("verifyForumId"):
        return None
    k = PROOF_KINDS[kind]
    today = dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).strftime("%m/%d")
    post = bot.start_forum_post(cfg["verifyForumId"], f"{k['emoji']} {k['label']} · {today}",
                                {"content": f"<@{discord_id}> {text}", "allowed_mentions": NO_MENTIONS},
                                [t for t in [cfg.get("verifyTags", {}).get(kind)] if t], file=file)
    return post.get("id")
