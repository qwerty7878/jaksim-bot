"""커뮤니티 허브 방식 (디스코드 서버 하나에 스터디 여러 개). 디스코드 전용 흐름.

/허브설정 -> 역할(@작심러·@직군)과 카테고리 5개를 만든다 (setup_hub 참고)
  📌 안내(모두) · 💬 커뮤니티(@작심러) · 🧭 직군 라운지(@직군) · 📚 스터디(@작심러, 스터디 채널은 스터디원만) · 🗂️ 내 공간(본인)
시작하기에서 직무 선택 -> welcome_member: 역할 부여 + 내 미션방(비공개 스레드)
스터디 개설 -> 모집 포럼 글(직무 분류·종류·상태 태그 + 참여 버튼)
참여 -> 인원이 차거나 개설자가 시작하면 직무 분류 카테고리에 비공개 채널 + 미션용 웹훅을 만든다.
"""

import datetime as dt
import re

from channels.discord_bot import (ADD_REACTIONS, BOT_ALLOW, CATEGORY, CREATE_PRIVATE_THREADS, CREATE_PUBLIC_THREADS,
                                  FORUM, MEMBER_ALLOW, READ_HISTORY, SEND_IN_THREADS, SEND_MESSAGES, TEXT,
                                  VIEW_CHANNEL, private_overwrites)
from core.jobs import FAMILIES, JOBS, KINDS, job_label

STATUS = {"recruiting": ("모집중", "🟢"), "active": ("진행중", "🔵"), "ended": ("종료", "⚫")}
NO_MENTIONS = {"parse": []}


def hub_message() -> dict:
    return {
        "content": ("## 🚀 작심삼백일\n공부했다는 말 대신, **봇이 확인한 증거**가 쌓이는 취준 스터디예요.\n"
                    "1. **시작하기**: 직무를 고르면 커뮤니티·직군 라운지가 열리고, 나만 보는 🗂️ 내 미션방이 생겨요\n"
                    "2. **스터디 찾기·개설**: 같은 직무끼리 모여요. 인원이 차면 비공개 채널이 자동으로 생겨요\n"
                    "3. **매일**: 아침 8시 미션 → 풀면 자동 체크 → 자정 결과\n"
                    "-# 인증은 `/인증`으로 올리면 AI가 확인해요. 결과는 🏆-랭킹의 주간 현황표에 모여요. 1일1지원은 지원 완료 메일로 자동 인증돼요."),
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


def _tag_ids(channel: dict) -> dict:
    return {t["name"]: t["id"] for t in channel.get("available_tags", [])}


# ── 서버 구조: 모두 / @작심러 / @직군 / 스터디원 / 나만 ──
LAYOUT_VERSION = 2
MEMBER_ROLE = ("작심러", 0x57F287)
QNA_TAGS = [("코테", "💻"), ("CS", "📘"), ("자소서", "✍️"), ("면접", "🎤"), ("포트폴리오", "📁"), ("기타", "💬")]
JOBS_TAGS = [("채용공고", "📮"), ("기사", "📰"), ("행사", "🎪"), ("공모전", "🏆"), ("자료", "📎")]
REVIEW_TAGS = [("서류합격", "📄"), ("최종합격", "🎉"), ("면접후기", "🎤")]
LOUNGE_TAGS = [("기술블로그", "📰"), ("공부자료", "📚"), ("질문", "🙋"), ("코드리뷰", "🔍"), ("면접후기", "🎤"), ("포트폴리오", "📁")]
OPEN_LOUNGES = ["dev"]  # 사람이 모이면 다른 직군도 여기에 추가 (/허브설정 다시 실행)


class Overwrites:
    """채널 권한 묶음. 역할 ID: @everyone = 서버 ID"""
    def __init__(self, guild_id: str, bot_id: str, member_role: str):
        self.g, self.bot, self.m = guild_id, bot_id, member_role

    def _bot(self):
        return {"id": self.bot, "type": 1, "allow": str(BOT_ALLOW), "deny": "0"}

    def public_read(self):  # 📌 안내: 누구나 읽기만
        return [{"id": self.g, "type": 0, "allow": str(VIEW_CHANNEL | READ_HISTORY | ADD_REACTIONS),
                 "deny": str(SEND_MESSAGES | CREATE_PUBLIC_THREADS | CREATE_PRIVATE_THREADS)}, self._bot()]

    def hidden(self):  # 카테고리 기본: 아무도 못 봄
        return [{"id": self.g, "type": 0, "allow": "0", "deny": str(VIEW_CHANNEL)}, self._bot()]

    def _for(self, role, allow, deny=0):
        return self.hidden() + [{"id": role, "type": 0, "allow": str(allow), "deny": str(deny)}]

    def members_talk(self, role=None):  # 글쓰기·포럼 글 올리기 가능
        return self._for(role or self.m, MEMBER_ALLOW | ADD_REACTIONS)

    def members_comment(self, role=None):  # 포럼: 글은 봇만, 댓글은 가능 (모집·인증)
        return self._for(role or self.m, VIEW_CHANNEL | READ_HISTORY | SEND_IN_THREADS | ADD_REACTIONS, SEND_MESSAGES)

    def members_read(self):  # 읽기만 (랭킹)
        return self._for(self.m, VIEW_CHANNEL | READ_HISTORY | ADD_REACTIONS,
                         SEND_MESSAGES | SEND_IN_THREADS | CREATE_PUBLIC_THREADS | CREATE_PRIVATE_THREADS)

    def my_room_parent(self):  # 내 미션방이 달리는 채널: 보이기만, 직접 글·스레드 못 만듦
        return self._for(self.m, VIEW_CHANNEL | READ_HISTORY | SEND_IN_THREADS,
                         SEND_MESSAGES | CREATE_PUBLIC_THREADS | CREATE_PRIVATE_THREADS)


def rules_message() -> dict:
    return {"content": ("## 📜 작심삼백일 규칙\n"
                        "1. **서로 존중**: 비난·조롱·차별 표현은 바로 경고, 반복되면 퇴장이에요.\n"
                        "2. **개인정보와 회사명**: 스터디 채널·인증에는 지원한 회사 이름을 쓰지 않아요. "
                        "지원 현황은 각자 🗂️ 내 미션방에서만 보여요.\n"
                        "3. **광고·도배 금지**: 강의·유료 서비스 홍보, 같은 글 반복은 삭제해요.\n"
                        "4. **인증은 정직하게**: 봇이 확인한 것만 완료로 세요. 남의 사진을 쓰면 퇴장이에요.\n"
                        "5. **스터디는 꾸준히**: 7일 동안 아무도 활동하지 않으면 경고 후 정리돼요.\n\n"
                        "**입장 방법**: 🚀-시작하기에서 **직무를 고르면** 커뮤니티·스터디·직군 라운지가 열리고, "
                        "나만 보는 🗂️ 내 미션방이 생겨요."),
            "allowed_mentions": NO_MENTIONS}


def room_intro() -> dict:
    return {"content": ("## 🗂️ 내 미션방\n이 채널 아래에 **사람마다 비공개 스레드**가 하나씩 생겨요. "
                        "나와 봇만 볼 수 있어서 미션, 면접 채점, 지원 현황 브리핑이 여기로 와요.\n"
                        "-# 스터디에 참여하면 미션은 스터디 채널로 가요. DM으로 받고 싶으면 `/설정` → DM으로 받기."),
            "allowed_mentions": NO_MENTIONS}


def _tags(pairs) -> list[dict]:
    return [_tag(n, e) for n, e in pairs]


def setup_hub(bot, repo, guild_id: str, bot_id: str) -> tuple[dict, list[str]]:
    """서버 구조를 만든다. 이미 있는 것은 그대로 두고 없는 것만 추가한다 (다시 실행해도 안전).
    예전 구조(📌 작심삼백일 카테고리 하나)는 시작 채널을 📌 안내로 옮기고, 그 카테고리를 📚 스터디로 바꾼다.
    반환: (설정, 새로 만든 것 이름 목록)"""
    cfg = {k: v for k, v in (repo.get_guild_config(guild_id) or {}).items()
           if k not in ("PK", "SK", "guildId", "updatedAt")}
    added: list[str] = []
    old_layout = bool(cfg.get("startChannelId")) and cfg.get("layout") != LAYOUT_VERSION

    roles = dict(cfg.get("roles") or {})
    if not roles.get("member"):
        roles["member"] = bot.create_role(guild_id, *MEMBER_ROLE)["id"]
        added.append("@작심러 역할")
    for k, f in FAMILIES.items():
        if not roles.get(f"family:{k}"):
            roles[f"family:{k}"] = bot.create_role(guild_id, f"{f['emoji']} {f['label']}")["id"]
            added.append(f"@{f['label']} 역할")
    cfg["roles"] = roles
    ow = Overwrites(guild_id, bot_id, roles["member"])

    def make(key, name, kind, parent=None, overwrites=None, topic=None, tags=None, label=None):
        if not cfg.get(key):
            ch = bot.create_channel(guild_id, name, kind, parent, overwrites, topic=topic, tags=tags)
            cfg[key] = ch["id"]
            added.append(label or name)
            return ch
        return None

    def pin_send(channel_id, payload):
        msg = bot.send(channel_id, payload)
        try:
            bot.pin(channel_id, msg["id"])
        except Exception as e:  # 고정은 실패해도 동작한다
            print({"level": "warn", "pin": repr(e)})
        return msg

    # 📌 안내 (모두)
    make("infoCategoryId", "📌 안내", CATEGORY, overwrites=ow.public_read())
    make("noticeChannelId", "📢-공지", TEXT, cfg["infoCategoryId"], ow.public_read(), topic="운영진 공지")
    if make("rulesChannelId", "📜-규칙", TEXT, cfg["infoCategoryId"], ow.public_read(), topic="입장 전 꼭 읽어 주세요"):
        pin_send(cfg["rulesChannelId"], rules_message())
    if make("startChannelId", "🚀-시작하기", TEXT, cfg["infoCategoryId"], ow.public_read(),
            topic="직무를 고르면 커뮤니티가 열려요"):
        cfg["hubMessageId"] = pin_send(cfg["startChannelId"], hub_message())["id"]
    elif old_layout:
        bot.edit_channel(cfg["startChannelId"], parent_id=cfg["infoCategoryId"], permission_overwrites=ow.public_read())
        added.append("🚀-시작하기를 📌 안내로 이동")

    # 💬 커뮤니티 (@작심러)
    make("communityCategoryId", "💬 커뮤니티", CATEGORY, overwrites=ow.members_talk())
    cid = cfg["communityCategoryId"]
    make("chatChannelId", "💬-자유수다", TEXT, cid, ow.members_talk())
    qna = make("qnaForumId", "🙋-질문답변", FORUM, cid, ow.members_talk(), topic="코테·CS·자소서·면접 질문", tags=_tags(QNA_TAGS))
    jobs = make("jobsForumId", "📰-취업정보", FORUM, cid, ow.members_talk(), topic="공고·기사·행사 공유", tags=_tags(JOBS_TAGS))
    make("reviewsForumId", "🎉-합격후기", FORUM, cid, ow.members_talk(), topic="서류·면접·최종 후기", tags=_tags(REVIEW_TAGS))
    make("rankingChannelId", "🏆-랭킹", TEXT, cid, ow.members_read(), topic="매주 월요일 봇이 올려요")
    for ch, key, pairs in ((qna, "qnaTags", QNA_TAGS), (jobs, "jobsTags", JOBS_TAGS)):
        if ch:
            cfg[key] = _tag_ids(ch)

    # 🧭 직군 라운지 (@직군)
    make("loungeCategoryId", "🧭 직군 라운지", CATEGORY, overwrites=ow.hidden())
    lounges, lounge_tags = dict(cfg.get("lounges") or {}), dict(cfg.get("loungeTags") or {})
    for fam in OPEN_LOUNGES:
        if not lounges.get(fam):
            f = FAMILIES[fam]
            ch = bot.create_channel(guild_id, f"{f['emoji']}-{f['label']}-라운지", FORUM, cfg["loungeCategoryId"],
                                    ow.members_talk(roles[f"family:{fam}"]),
                                    topic=f"{f['label']} 직군만 보여요 · 기술 블로그 새 글이 매일 아침 올라와요",
                                    tags=_tags(LOUNGE_TAGS))
            lounges[fam], lounge_tags[fam] = ch["id"], _tag_ids(ch)
            added.append(f"{f['emoji']}-{f['label']}-라운지")
    cfg["lounges"], cfg["loungeTags"] = lounges, lounge_tags

    # 📚 스터디 (@작심러, 스터디 채널은 스터디원만)
    if cfg.get("categoryId") and old_layout:  # 예전 '📌 작심삼백일' 카테고리를 그대로 쓴다
        bot.edit_channel(cfg["categoryId"], name="📚 스터디", permission_overwrites=ow.members_comment())
        for key in ("recruitForumId", "verifyForumId"):
            if cfg.get(key):
                bot.edit_channel(cfg[key], permission_overwrites=ow.members_comment())
        added.append("📚 스터디 (기존 채널을 @작심러 전용으로)")
    make("categoryId", "📚 스터디", CATEGORY, overwrites=ow.members_comment())
    recruit = make("recruitForumId", "📋-스터디-모집", FORUM, cfg["categoryId"], ow.members_comment(),
                   topic="스터디 개설은 🚀-시작하기의 버튼으로 (댓글로 질문 가능)", tags=recruit_tags())
    if recruit:
        rt = _tag_ids(recruit)
        cfg["recruitTags"] = {**{f"family:{k}": rt.get(v["label"]) for k, v in FAMILIES.items()},
                              **{f"kind:{k}": rt.get(v["label"]) for k, v in KINDS.items()},
                              **{f"status:{k}": rt.get(v[0]) for k, v in STATUS.items()}}
    cfg.setdefault("familyCategories", {})

    # 🗂️ 내 공간 (본인 + 봇)
    make("myCategoryId", "🗂️ 내 공간", CATEGORY, overwrites=ow.my_room_parent())
    if make("myChannelId", "🗂️-내-미션", TEXT, cfg["myCategoryId"], ow.my_room_parent(),
            topic="사람마다 비공개 스레드가 생겨요 (나와 봇만 보여요)"):
        pin_send(cfg["myChannelId"], room_intro())
    if not cfg.get("myWebhook"):
        cfg["myWebhook"] = bot.create_webhook(cfg["myChannelId"])

    cfg["layout"] = LAYOUT_VERSION
    repo.save_guild_config(guild_id, cfg)
    return cfg, added


def welcome_member(bot, repo, cfg: dict, guild_id: str, discord_id: str, display_name: str) -> dict:
    """직무를 고른 사람: @작심러·@직군 역할을 주고, 내 미션방(비공개 스레드)을 만든다. 다시 불러도 안전.
    반환: {"ok", "room": 스레드 ID 또는 None, "new_room": 이번에 만들었는지}"""
    from core.jobs import family_of, job_of
    roles = cfg.get("roles") or {}
    uid = repo.ensure_user(discord_id)
    p = repo.get_profile(uid) or {}
    fam = family_of(job_of(p))
    if not (fam and roles.get("member")):
        return {"ok": False, "room": None, "new_room": False}
    bot.add_role(guild_id, discord_id, roles["member"])
    for k in FAMILIES:  # 직무를 바꾸면 직군 역할도 바뀐다
        rid = roles.get(f"family:{k}")
        if not rid:
            continue
        if k == fam:
            bot.add_role(guild_id, discord_id, rid)
        elif p.get("familyRole") == k:
            bot.remove_role(guild_id, discord_id, rid)
    if p.get("familyRole") != fam:
        repo.set_profile_fields(uid, familyRole=fam)
    if p.get("myRoomGuild") == guild_id and p.get("myRoomId"):
        return {"ok": True, "room": p["myRoomId"], "new_room": False}
    if not (cfg.get("myChannelId") and cfg.get("myWebhook")):
        return {"ok": True, "room": None, "new_room": False}
    t = bot.create_private_thread(cfg["myChannelId"], f"🗂️ {display_name}의 미션방")
    bot.add_thread_member(t["id"], discord_id)
    repo.set_profile_fields(uid, myRoomId=t["id"], myRoomGuild=guild_id,
                            myRoomUrl=f"{cfg['myWebhook']}#thread={t['id']}")
    bot.send(t["id"], {"content": f"<@{discord_id}> 🗂️ **내 미션방**이에요. 나와 봇만 볼 수 있어요.\n"
                                  "- 아침 8시 미션, 면접 [답변하기] 버튼, 밤 10시 리마인드가 여기로 와요\n"
                                  "- 스터디에 참여하면 그때부터는 스터디 채널로 가요\n"
                                  "-# 개수·습관·받는 곳은 `/설정`에서 바꿀 수 있어요.",
                       "allowed_mentions": {"users": [discord_id]}})
    return {"ok": True, "room": t["id"], "new_room": True}


BOARD_MARKS = {"done": "✅", "part": "🔺", "none": "❌", "off": "➖", "wait": "⬜"}


def board_message(view: dict) -> dict | None:
    """주간 현황표. 이름은 멘션으로 보이지만 알림은 가지 않는다. 2000자를 넘으면 세부 개수부터 줄인다"""
    if not view["rows"]:
        return None
    s, e, j = view["start"], view["end"], view["judged"]
    head = [f"## 📋 주간 현황표 · {s.month}/{s.day} ~ {e.month}/{e.day}",
            f"-# 왼쪽부터 월·화·수·목·금·토·일 · {'이번 주 최종 결과' if j == e else f'{j.month}/{j.day}까지 반영'}"]
    foot = "-# ✅ 전부 완료 · 🔺 일부 · ❌ 하나도 안 함 · ➖ 미션 없음 · ⬜ 아직\n-# 매일 자정에 이 표가 바뀌어요"
    people = []
    for r in view["rows"]:
        line = ("".join(BOARD_MARKS[m] for m in r["marks"]) + f" <@{r['discordId']}> · **{r['days']}일** 성공 · "
                f"완료 {r['done']}/{r['total']} ({r['done'] * 100 // r['total']}%)")
        people.append((line, "-# " + " · ".join(f"{k} {n}" for k, n in r["kinds"])))
    for detail in (True, False):
        text = "\n".join(head + [x for p in people for x in (p if detail else p[:1])] + [foot])
        if len(text) <= 2000:
            break
    else:
        lines = [p[0] for p in people]
        while len(text) > 2000:
            lines.pop()
            text = "\n".join(head + lines + [f"…외 {len(people) - len(lines)}명", foot])
    return {"content": text, "allowed_mentions": NO_MENTIONS}


def ranking_message(profiles: list[dict], week_label: str) -> dict | None:
    from core.levels import level_of
    rows = sorted((p for p in profiles if int(p.get("points") or 0) > 0),
                  key=lambda p: (-int(p.get("points") or 0), -int(p.get("streak") or 0)))[:10]
    if not rows:
        return None
    medals = ["🥇", "🥈", "🥉"]
    lines = [f"## 🏆 {week_label} 랭킹"]
    for i, p in enumerate(rows):
        lv, _ = level_of(int(p.get("points") or 0))
        lines.append(f"{medals[i] if i < 3 else f'{i + 1}.'} <@{p['discordId']}> · Lv{lv} · "
                     f"{int(p.get('points') or 0)}점 · 🔥 {int(p.get('streak') or 0)}일")
    lines.append("-# 미션 성공 +10 · 인증 +5 · 지원 +5. 이번 주도 화이팅!")
    return {"content": "\n".join(lines), "allowed_mentions": NO_MENTIONS}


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
