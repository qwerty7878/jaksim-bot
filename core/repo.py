"""DynamoDB 저장소. 테이블 1개 (PK/SK).

사용자는 자체 ID(UUID)로 저장하고, 디스코드 계정은 '연결 계정'으로 따로 둔다.
  PK=LINK#discord#{디스코드ID}  SK=LINK      -> userId
  PK=USER#{userId}              SK=PROFILE   -> 백준 아이디, 기준 티어 등
  PK=USER#{userId}              SK=MISSION#{YYYY-MM-DD}  -> 미션 항목, 디스코드 메시지 ID
  PK=LINK#github#{owner/repo}   SK=LINK      -> userId, 웹훅 비밀값

스터디(테넌트): 디스코드 서버 1개 = 스터디 1개
  PK=LINK#guild#{서버ID}        SK=LINK      -> studyId
  PK=STUDY#{studyId}            SK=META      -> 서버 ID, 시간대, 요금제, 채널 웹훅
  PK=STUDY#{studyId}            SK=MEMBER#{userId}  -> 역할(owner/admin/member), 가입일
  PK=USER#{userId}              SK=STUDY#{studyId}  -> 내가 속한 스터디 (역방향 조회)

운영용
  PK=USER#{userId}              SK=USAGE#{YYYY-MM-DD}  -> 그날 AI 호출 수 (3일 뒤 자동 삭제)
  PK=DEDUP#{키}                 SK=DEDUP     -> 한 번만 처리할 작업 표시 (7일 뒤 자동 삭제)

해설 보기 색인 (읽기 전용, scripts/load_explain_index.py 로만 넣음)
  PK=EXPLAIN#{버전}#{CS 기본 질문 id}  SK=INDEX    -> 핵심별 근거 글, 출처, 저작권 표시
  PK=EXPLAIN#{버전}#LICENSE     SK={자료 이름}  -> MIT 고지 전문
"""

import datetime as dt
from decimal import Decimal
import os
import secrets
import uuid

import time

import boto3
from boto3.dynamodb.conditions import Attr, Key
from botocore.exceptions import ClientError

DEFAULT_TIMEZONE = "Asia/Seoul"
DEFAULT_PLAN = "free"


def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


def _conditional_failed(e: ClientError) -> bool:
    return e.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException"


def _plain(value):
    """DynamoDB가 돌려주는 Decimal을 int/float로 바꾼다 (중첩 dict/list 포함)"""
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, list):
        return [_plain(v) for v in value]
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    return value


class Repo:
    def __init__(self, table_name: str | None = None):
        self.table = boto3.resource("dynamodb").Table(table_name or os.environ["TABLE_NAME"])

    # ── 사용자 ──
    def find_user_id_by_discord(self, discord_id: str) -> str | None:
        item = self.table.get_item(Key={"PK": f"LINK#discord#{discord_id}", "SK": "LINK"}).get("Item")
        return item["userId"] if item else None

    def save_profile(self, discord_id: str, boj_handle: str, solved_handle: str, base_level: int, level_source: str) -> tuple[str, bool]:
        """처음이면 사용자 생성, 있으면 프로필 갱신. (userId, 새로_만들었는지) 반환"""
        user_id = self.find_user_id_by_discord(discord_id)
        created = user_id is None
        now = _now()

        if created:
            user_id = str(uuid.uuid4())
            self.table.put_item(Item={
                "PK": f"LINK#discord#{discord_id}", "SK": "LINK",
                "userId": user_id, "createdAt": now,
            })

        # update_item: 다시 /등록 해도 연속 기록·깃허브 연결 같은 다른 값은 지우지 않는다
        self.table.update_item(
            Key={"PK": f"USER#{user_id}", "SK": "PROFILE"},
            UpdateExpression=(
                "SET userId = :u, discordId = :d, bojHandle = :b, solvedHandle = :s, "
                "baseLevel = :l, levelSource = :src, updatedAt = :now, "
                "#tz = if_not_exists(#tz, :tz), #plan = if_not_exists(#plan, :plan)"
            ),
            ExpressionAttributeNames={"#plan": "plan", "#tz": "timezone"},  # 둘 다 DynamoDB 예약어
            ExpressionAttributeValues={
                ":u": user_id, ":d": discord_id,
                ":b": boj_handle,      # 백준 아이디 (문제 링크·깃허브 판정용)
                ":s": solved_handle,   # solved.ac 핸들 (추천 검색용)
                ":l": base_level, ":src": level_source,  # "solvedac" | "manual"
                ":now": now,
                ":tz": DEFAULT_TIMEZONE, ":plan": DEFAULT_PLAN,  # 처음 한 번만 넣고 이후엔 유지
            },
        )
        return user_id, created

    def get_profile(self, user_id: str) -> dict | None:
        return _plain(self.table.get_item(Key={"PK": f"USER#{user_id}", "SK": "PROFILE"}).get("Item"))

    # ── 깃허브 연결 ──
    def save_github_link(self, user_id: str, repo: str) -> str:
        """저장소를 사용자에 연결하고 웹훅 비밀값을 새로 만들어 돌려준다"""
        secret = secrets.token_urlsafe(24)
        self.table.put_item(Item={"PK": f"LINK#github#{repo}", "SK": "LINK", "userId": user_id, "secret": secret})
        self.table.update_item(
            Key={"PK": f"USER#{user_id}", "SK": "PROFILE"},
            UpdateExpression="SET githubRepo = :r",
            ExpressionAttributeValues={":r": repo},
        )
        return secret

    def find_github_link(self, repo: str) -> dict | None:
        return self.table.get_item(Key={"PK": f"LINK#github#{repo}", "SK": "LINK"}).get("Item")

    def list_profiles(self) -> list[dict]:
        # 사용자가 수십 명 수준이라 Scan으로 충분하다. 커지면 GSI로 바꾼다.
        items, kwargs = [], {"FilterExpression": Attr("SK").eq("PROFILE")}
        while True:
            res = self.table.scan(**kwargs)
            items.extend(res.get("Items", []))
            if "LastEvaluatedKey" not in res:
                return _plain(items)
            kwargs["ExclusiveStartKey"] = res["LastEvaluatedKey"]

    # ── 미션 ──
    def save_mission(self, user_id: str, day: dt.date, items: list[dict], notes: list[str] | None = None) -> None:
        self.table.put_item(Item={
            "PK": f"USER#{user_id}", "SK": f"MISSION#{day.isoformat()}",
            "date": day.isoformat(),
            "items": items,
            "notes": notes or [],  # 미션 아래 브리핑 (예: 면접 진행 중인 회사)
            "result": "pending",
        })

    def set_mission_notes(self, user_id: str, day: dt.date, notes: list[str]) -> None:
        self.table.update_item(Key={"PK": f"USER#{user_id}", "SK": f"MISSION#{day.isoformat()}"},
                               UpdateExpression="SET notes = :n", ExpressionAttributeValues={":n": notes})

    def set_goal(self, user_id: str, goal: str) -> None:
        self.table.update_item(Key={"PK": f"USER#{user_id}", "SK": "PROFILE"},
                               UpdateExpression="SET goal = :g", ExpressionAttributeValues={":g": goal})

    def set_apply_settings(self, user_id: str, database_id: str | None, daily_goal: int | None) -> None:
        """노션 지원 현황 DB와 하루 지원 목표. None인 값은 그대로 둔다"""
        sets, values = [], {}
        if database_id is not None:
            sets.append("notionApplyDbId = :db"); values[":db"] = database_id
        if daily_goal is not None:
            sets.append("applyDailyGoal = :g"); values[":g"] = daily_goal
        if sets:
            self.table.update_item(Key={"PK": f"USER#{user_id}", "SK": "PROFILE"},
                                   UpdateExpression="SET " + ", ".join(sets), ExpressionAttributeValues=values)

    def get_mission(self, user_id: str, day: dt.date) -> dict | None:
        return _plain(self.table.get_item(Key={"PK": f"USER#{user_id}", "SK": f"MISSION#{day.isoformat()}"}).get("Item"))

    def update_mission_items(self, user_id: str, day: dt.date, items: list[dict]) -> None:
        self.table.update_item(
            Key={"PK": f"USER#{user_id}", "SK": f"MISSION#{day.isoformat()}"},
            UpdateExpression="SET #i = :i",
            ExpressionAttributeNames={"#i": "items"},
            ExpressionAttributeValues={":i": items},
        )

    def set_mission_item(self, user_id: str, day: dt.date, index: int, item_id, fields: dict) -> bool:
        """미션의 index번째 항목에 fields만 덮어쓴다 (다른 항목의 완료 기록은 건드리지 않음).
        그 자리에 다른 항목(item_id가 다름)이 있으면 쓰지 않고 False"""
        names = {"#i": "items", "#id": "id"}
        values = {":id": item_id}
        sets = []
        for n, (k, v) in enumerate(fields.items()):
            names[f"#f{n}"] = k
            values[f":v{n}"] = v
            sets.append(f"#i[{int(index)}].#f{n} = :v{n}")
        try:
            self.table.update_item(
                Key={"PK": f"USER#{user_id}", "SK": f"MISSION#{day.isoformat()}"},
                UpdateExpression="SET " + ", ".join(sets),
                ConditionExpression=f"#i[{int(index)}].#id = :id",
                ExpressionAttributeNames=names, ExpressionAttributeValues=values,
            )
            return True
        except ClientError as e:
            if _conditional_failed(e):
                return False
            raise

    def set_mission_result(self, user_id: str, day: dt.date, result: str, done: int, total: int) -> None:
        self.table.update_item(
            Key={"PK": f"USER#{user_id}", "SK": f"MISSION#{day.isoformat()}"},
            UpdateExpression="SET #r = :r, doneCount = :d, totalCount = :t",
            ExpressionAttributeNames={"#r": "result"},
            ExpressionAttributeValues={":r": result, ":d": done, ":t": total},
        )

    def set_streak(self, user_id: str, streak: int, best: int, last_day: dt.date) -> None:
        self.table.update_item(
            Key={"PK": f"USER#{user_id}", "SK": "PROFILE"},
            UpdateExpression="SET streak = :s, bestStreak = :b, streakDate = :d",
            ExpressionAttributeValues={":s": streak, ":b": best, ":d": last_day.isoformat()},
        )

    def set_mission_message(self, user_id: str, day: dt.date, message_id: str) -> None:
        self.table.update_item(
            Key={"PK": f"USER#{user_id}", "SK": f"MISSION#{day.isoformat()}"},
            UpdateExpression="SET messageId = :m",
            ExpressionAttributeValues={":m": message_id},
        )

    # ── 스터디 (테넌트) ──
    def get_study(self, study_id: str) -> dict | None:
        return _plain(self.table.get_item(Key={"PK": f"STUDY#{study_id}", "SK": "META"}).get("Item"))

    def get_study_by_guild(self, guild_id: str) -> dict | None:
        link = self.table.get_item(Key={"PK": f"LINK#guild#{guild_id}", "SK": "LINK"}).get("Item")
        return self.get_study(link["studyId"]) if link else None

    def join_study_for_guild(self, guild_id: str, user_id: str) -> tuple[dict, str, bool]:
        """서버의 스터디에 가입시킨다. 스터디가 없으면 만들고, 만든 사람이 스터디장이 된다.
        (스터디, 내 역할, 이번에_새로_가입했는지) 반환"""
        study = self.get_study_by_guild(guild_id)
        if study is None:
            study_id = str(uuid.uuid4())
            try:
                # 두 사람이 동시에 /등록 해도 스터디는 하나만 생기게 조건부로 만든다
                self.table.put_item(Item={"PK": f"LINK#guild#{guild_id}", "SK": "LINK", "studyId": study_id},
                                    ConditionExpression="attribute_not_exists(PK)")
                study = {"PK": f"STUDY#{study_id}", "SK": "META", "studyId": study_id, "guildId": guild_id,
                         "timezone": DEFAULT_TIMEZONE, "plan": DEFAULT_PLAN, "createdAt": _now()}
                self.table.put_item(Item=study)
            except ClientError as e:
                if not _conditional_failed(e):
                    raise
                study = self.get_study_by_guild(guild_id)
        study_id = study["studyId"]
        member = self.get_membership(study_id, user_id)
        if member:
            return study, member["role"], False
        role = "member" if self.list_members(study_id) else "owner"
        self._put_membership(study_id, user_id, role)
        return study, role, True

    def _put_membership(self, study_id: str, user_id: str, role: str, primary: bool = True) -> None:
        now = _now()
        self.table.put_item(Item={"PK": f"STUDY#{study_id}", "SK": f"MEMBER#{user_id}",
                                  "studyId": study_id, "userId": user_id, "role": role, "joinedAt": now})
        self.table.put_item(Item={"PK": f"USER#{user_id}", "SK": f"STUDY#{study_id}",
                                  "studyId": study_id, "role": role, "joinedAt": now})
        if not primary:  # 허브 스터디는 채널이 생긴 뒤에 기본 스터디가 된다 (set_primary_study)
            return
        # 처음 가입한 스터디가 미션을 받는 기본 스터디가 된다
        self.table.update_item(
            Key={"PK": f"USER#{user_id}", "SK": "PROFILE"},
            UpdateExpression="SET primaryStudyId = if_not_exists(primaryStudyId, :s)",
            ExpressionAttributeValues={":s": study_id},
        )

    def get_membership(self, study_id: str, user_id: str) -> dict | None:
        return _plain(self.table.get_item(Key={"PK": f"STUDY#{study_id}", "SK": f"MEMBER#{user_id}"}).get("Item"))

    def set_member_role(self, study_id: str, user_id: str, role: str) -> None:
        for key in ({"PK": f"STUDY#{study_id}", "SK": f"MEMBER#{user_id}"},
                    {"PK": f"USER#{user_id}", "SK": f"STUDY#{study_id}"}):
            self.table.update_item(Key=key, UpdateExpression="SET #r = :r",
                                   ExpressionAttributeNames={"#r": "role"}, ExpressionAttributeValues={":r": role})

    def _query_all(self, pk: str, sk_prefix: str) -> list[dict]:
        cond = Key("PK").eq(pk) & Key("SK").begins_with(sk_prefix) if sk_prefix else Key("PK").eq(pk)
        items, kwargs = [], {"KeyConditionExpression": cond}
        while True:
            res = self.table.query(**kwargs)
            items.extend(res.get("Items", []))
            if "LastEvaluatedKey" not in res:
                return _plain(items)
            kwargs["ExclusiveStartKey"] = res["LastEvaluatedKey"]

    def list_members(self, study_id: str) -> list[dict]:
        return sorted(self._query_all(f"STUDY#{study_id}", "MEMBER#"), key=lambda m: m.get("joinedAt", ""))

    def list_user_studies(self, user_id: str) -> list[dict]:
        return self._query_all(f"USER#{user_id}", "STUDY#")

    def list_studies(self) -> list[dict]:
        items, kwargs = [], {"FilterExpression": Attr("SK").eq("META") & Attr("PK").begins_with("STUDY#")}
        while True:
            res = self.table.scan(**kwargs)
            items.extend(res.get("Items", []))
            if "LastEvaluatedKey" not in res:
                return _plain(items)
            kwargs["ExclusiveStartKey"] = res["LastEvaluatedKey"]

    def set_study_webhook(self, study_id: str, webhook_url: str | None) -> None:
        if webhook_url:
            self.table.update_item(Key={"PK": f"STUDY#{study_id}", "SK": "META"},
                                   UpdateExpression="SET webhookUrl = :w", ExpressionAttributeValues={":w": webhook_url})
        else:
            self.table.update_item(Key={"PK": f"STUDY#{study_id}", "SK": "META"}, UpdateExpression="REMOVE webhookUrl")

    # ── 해설 보기 색인 (읽기만) ──
    def get_explain_index(self, qid) -> dict | None:
        from core.explain import INDEX_VERSION
        return _plain(self.table.get_item(Key={"PK": f"EXPLAIN#{INDEX_VERSION}#{qid}", "SK": "INDEX"}).get("Item"))

    # ── 사용 한도 · 중복 방지 ──
    def consume_ai_quota(self, user_id: str, day: dt.date, limit: int, attr: str = "aiCalls") -> bool:
        """오늘 AI 호출 수를 1 올린다. 한도를 넘으면 올리지 않고 False. attr로 용도별(메일 분류 등) 따로 센다"""
        try:
            self.table.update_item(
                Key={"PK": f"USER#{user_id}", "SK": f"USAGE#{day.isoformat()}"},
                UpdateExpression="ADD #c :one SET #t = if_not_exists(#t, :ttl)",
                ConditionExpression="attribute_not_exists(#c) OR #c < :lim",
                ExpressionAttributeNames={"#t": "ttl", "#c": attr},
                ExpressionAttributeValues={":one": 1, ":lim": limit, ":ttl": int(time.time()) + 3 * 86400},
            )
            return True
        except ClientError as e:
            if _conditional_failed(e):
                return False
            raise

    def refund_ai_quota(self, user_id: str, day: dt.date, attr: str = "aiCalls") -> None:
        """AI 호출이 실패했을 때 한도에서 1을 돌려준다 (실패한 시도로 하루 한도가 줄지 않게)"""
        try:
            self.table.update_item(Key={"PK": f"USER#{user_id}", "SK": f"USAGE#{day.isoformat()}"},
                                   UpdateExpression="ADD #c :minus", ConditionExpression="#c > :zero",
                                   ExpressionAttributeNames={"#c": attr},
                                   ExpressionAttributeValues={":minus": -1, ":zero": 0})
        except ClientError as e:
            if not _conditional_failed(e):
                raise

    def claim_once(self, key: str, ttl_days: int = 7) -> bool:
        """처음 부르면 True, 같은 키로 다시 부르면 False (재시도·중복 전달 방지)"""
        try:
            self.table.put_item(Item={"PK": f"DEDUP#{key}", "SK": "DEDUP", "ttl": int(time.time()) + ttl_days * 86400},
                                ConditionExpression="attribute_not_exists(PK)")
            return True
        except ClientError as e:
            if _conditional_failed(e):
                return False
            raise

    def release(self, key: str) -> None:
        """claim_once 표시를 지운다 (처리에 실패해서 다음에 다시 시도해야 할 때)"""
        self.table.delete_item(Key={"PK": f"DEDUP#{key}", "SK": "DEDUP"})

    # ── 메일로 확인한 지원 날짜 (노션 페이지별) ──
    def save_apply_day(self, user_id: str, page_id: str, day: dt.date | None) -> None:
        """day=None: 메일로 만든 행이지만 지원한 날을 모름 (불합격 메일 등)"""
        self.table.put_item(Item={"PK": f"USER#{user_id}", "SK": f"APPLYDAY#{page_id}",
                                  "day": day.isoformat() if day else None})

    def get_apply_days(self, user_id: str) -> dict:
        return {it["SK"].split("#", 1)[1]: dt.date.fromisoformat(it["day"]) if it.get("day") else None
                for it in self._query_all(f"USER#{user_id}", "APPLYDAY#")}

    # ── 메일 연결 (Apps Script) ──
    def save_mail_link(self, user_id: str) -> tuple[str, str]:
        """새 연결 키·비밀값을 만들고 예전 것은 지운다. (key, secret) 반환"""
        old = (self.get_profile(user_id) or {}).get("mailKey")
        if old:
            self.table.delete_item(Key={"PK": f"LINK#mail#{old}", "SK": "LINK"})
        key, secret = secrets.token_urlsafe(9), secrets.token_urlsafe(24)
        self.table.put_item(Item={"PK": f"LINK#mail#{key}", "SK": "LINK", "userId": user_id, "secret": secret})
        self.table.update_item(Key={"PK": f"USER#{user_id}", "SK": "PROFILE"},
                               UpdateExpression="SET mailKey = :k", ExpressionAttributeValues={":k": key})
        return key, secret

    def find_mail_link(self, key: str) -> dict | None:
        return self.table.get_item(Key={"PK": f"LINK#mail#{key}", "SK": "LINK"}).get("Item")

    # ── 사용자 (백준 없이 시작하는 직무용) ──
    def ensure_user(self, discord_id: str) -> str:
        """디스코드 계정에 연결된 사용자가 없으면 만든다 (직무만 고르고 시작하는 경우)"""
        uid = self.find_user_id_by_discord(discord_id)
        if uid:
            return uid
        uid, now = str(uuid.uuid4()), _now()
        try:
            self.table.put_item(Item={"PK": f"LINK#discord#{discord_id}", "SK": "LINK", "userId": uid, "createdAt": now},
                                ConditionExpression="attribute_not_exists(PK)")
        except ClientError as e:
            if not _conditional_failed(e):
                raise
            return self.find_user_id_by_discord(discord_id)
        self.table.update_item(
            Key={"PK": f"USER#{uid}", "SK": "PROFILE"},
            UpdateExpression="SET userId = :u, discordId = :d, #tz = :tz, #plan = :plan, createdAt = :now",
            ExpressionAttributeNames={"#tz": "timezone", "#plan": "plan"},
            ExpressionAttributeValues={":u": uid, ":d": discord_id, ":tz": DEFAULT_TIMEZONE, ":plan": DEFAULT_PLAN,
                                       ":now": now},
        )
        return uid

    # ── 약점 반복: 통과 못 한 면접 질문 ──
    def save_weak(self, user_id: str, key: str, item: dict, due: dt.date) -> None:
        self.table.update_item(Key={"PK": f"USER#{user_id}", "SK": f"WEAK#{key}"},
                               UpdateExpression="SET #i = :i, due = :d ADD tries :one",
                               ExpressionAttributeNames={"#i": "item"},
                               ExpressionAttributeValues={":i": item, ":d": due.isoformat(), ":one": 1})

    def due_weak(self, user_id: str, day: dt.date) -> list[dict]:
        from boto3.dynamodb.conditions import Key
        res = self.table.query(KeyConditionExpression=Key("PK").eq(f"USER#{user_id}") & Key("SK").begins_with("WEAK#"))
        return sorted([w for w in res.get("Items", []) if w.get("due", "9999") <= day.isoformat()],
                      key=lambda w: w["due"])

    def clear_weak(self, user_id: str, key: str) -> None:
        self.table.delete_item(Key={"PK": f"USER#{user_id}", "SK": f"WEAK#{key}"})

    def set_profile_fields(self, user_id: str, **fields) -> None:
        """프로필의 간단한 값들 (예: notionScrapDbId, applyDateProp)"""
        if not fields:
            return
        names = {f"#f{i}": k for i, k in enumerate(fields)}
        values = {f":v{i}": v for i, v in enumerate(fields.values())}
        self.table.update_item(Key={"PK": f"USER#{user_id}", "SK": "PROFILE"},
                               UpdateExpression="SET " + ", ".join(f"#f{i} = :v{i}" for i in range(len(fields))),
                               ExpressionAttributeNames=names, ExpressionAttributeValues=values)

    def set_settings(self, user_id: str, settings: dict) -> None:
        self.table.update_item(Key={"PK": f"USER#{user_id}", "SK": "PROFILE"},
                               UpdateExpression="SET settings = :s", ExpressionAttributeValues={":s": settings})

    def set_solo(self, user_id: str, solo: bool) -> None:
        self.table.update_item(Key={"PK": f"USER#{user_id}", "SK": "PROFILE"},
                               UpdateExpression="SET solo = :s", ExpressionAttributeValues={":s": solo})

    def set_certs(self, user_id: str, certs: list[dict]) -> None:
        self.table.update_item(Key={"PK": f"USER#{user_id}", "SK": "PROFILE"},
                               UpdateExpression="SET certs = :c", ExpressionAttributeValues={":c": certs})

    def set_job(self, user_id: str, job: str) -> None:
        self.table.update_item(Key={"PK": f"USER#{user_id}", "SK": "PROFILE"},
                               UpdateExpression="SET job = :j", ExpressionAttributeValues={":j": job})

    def set_home_guild(self, user_id: str, guild_id: str) -> None:
        """처음 등록한 서버 (허브 서버 사용자는 스터디에 참여하기 전까지 미션을 받지 않는다)"""
        self.table.update_item(Key={"PK": f"USER#{user_id}", "SK": "PROFILE"},
                               UpdateExpression="SET homeGuildId = if_not_exists(homeGuildId, :g)",
                               ExpressionAttributeValues={":g": guild_id})

    def add_points(self, user_id: str, n: int) -> int:
        res = self.table.update_item(Key={"PK": f"USER#{user_id}", "SK": "PROFILE"},
                                     UpdateExpression="ADD points :n", ExpressionAttributeValues={":n": n},
                                     ReturnValues="UPDATED_NEW")
        return int(res.get("Attributes", {}).get("points", 0))

    # ── 커뮤니티 허브 (서버 하나에 스터디 여러 개) ──
    def get_guild_config(self, guild_id: str | None) -> dict | None:
        if not guild_id:
            return None
        return _plain(self.table.get_item(Key={"PK": f"GUILD#{guild_id}", "SK": "CONFIG"}).get("Item"))

    def list_guild_configs(self) -> list[dict]:
        items, kwargs = [], {"FilterExpression": Attr("SK").eq("CONFIG") & Attr("PK").begins_with("GUILD#")}
        while True:
            res = self.table.scan(**kwargs)
            items.extend(res.get("Items", []))
            if "LastEvaluatedKey" not in res:
                return _plain(items)
            kwargs["ExclusiveStartKey"] = res["LastEvaluatedKey"]

    # ── 라운지 피드 글 (스크랩 버튼용, 90일 보관) ──
    def save_feed_item(self, iid: str, title: str, url: str, source: str) -> None:
        import time
        self.table.put_item(Item={"PK": f"FEED#{iid}", "SK": "META", "title": title, "url": url, "source": source,
                                  "ttl": int(time.time()) + 90 * 86400})

    def get_feed_item(self, iid: str) -> dict | None:
        return _plain(self.table.get_item(Key={"PK": f"FEED#{iid}", "SK": "META"}).get("Item"))

    def save_guild_config(self, guild_id: str, cfg: dict) -> None:
        self.table.put_item(Item={**cfg, "PK": f"GUILD#{guild_id}", "SK": "CONFIG", "guildId": guild_id,
                                  "updatedAt": _now()})

    # ── 개발 라운지의 CS 공부 자료 글 (core/library.py) ──
    def get_library(self, guild_id: str) -> dict:
        item = self.table.get_item(Key={"PK": f"GUILD#{guild_id}", "SK": "LIBRARY"}).get("Item")
        return _plain(item or {}).get("posts") or {}

    def save_library(self, guild_id: str, posts: dict) -> None:
        self.table.put_item(Item={"PK": f"GUILD#{guild_id}", "SK": "LIBRARY", "posts": posts, "updatedAt": _now()})

    # ── 주간 현황표 메시지 (주마다 하나, 매일 같은 메시지를 고친다) ──
    def get_board_message(self, guild_id: str, week: dt.date) -> str | None:
        item = self.table.get_item(Key={"PK": f"GUILD#{guild_id}", "SK": f"BOARD#{week.isoformat()}"}).get("Item")
        return (item or {}).get("messageId")

    def save_board_message(self, guild_id: str, week: dt.date, message_id: str) -> None:
        self.table.put_item(Item={"PK": f"GUILD#{guild_id}", "SK": f"BOARD#{week.isoformat()}", "messageId": message_id})

    def create_hub_study(self, guild_id: str, owner_id: str, fields: dict) -> dict:
        """모집 중인 스터디를 만든다. fields: name, job, family, kind, capacity, period, mode, intro"""
        sid = str(uuid.uuid4())
        study = {"PK": f"STUDY#{sid}", "SK": "META", "studyId": sid, "guildId": guild_id, "mode": "hub",
                 "status": "recruiting", "ownerId": owner_id, "timezone": DEFAULT_TIMEZONE, "plan": DEFAULT_PLAN,
                 "createdAt": _now(), **fields}
        self.table.put_item(Item=study)
        self.table.put_item(Item={"PK": f"RECRUIT#{guild_id}#{fields['family']}", "SK": f"STUDY#{sid}",
                                  "studyId": sid, "createdAt": study["createdAt"]})
        self._put_membership(sid, owner_id, "owner", primary=False)
        return _plain(study)

    def update_study(self, study_id: str, **fields) -> None:
        if not fields:
            return
        names = {f"#f{i}": k for i, k in enumerate(fields)}
        values = {f":v{i}": v for i, v in enumerate(fields.values())}
        self.table.update_item(Key={"PK": f"STUDY#{study_id}", "SK": "META"},
                               UpdateExpression="SET " + ", ".join(f"#f{i} = :v{i}" for i in range(len(fields))),
                               ExpressionAttributeNames=names, ExpressionAttributeValues=values)

    def close_recruit(self, guild_id: str, family: str, study_id: str) -> None:
        self.table.delete_item(Key={"PK": f"RECRUIT#{guild_id}#{family}", "SK": f"STUDY#{study_id}"})

    def list_recruiting(self, guild_id: str, family: str) -> list[dict]:
        ids = [x["studyId"] for x in self._query_all(f"RECRUIT#{guild_id}#{family}", "STUDY#")]
        studies = [self.get_study(i) for i in ids]
        return sorted([s for s in studies if s and s.get("status") == "recruiting"],
                      key=lambda s: s.get("createdAt", ""), reverse=True)

    def join_hub_study(self, study_id: str, user_id: str) -> str:
        """반환: joined | already | full | closed"""
        study = self.get_study(study_id)
        if not study or study.get("status") != "recruiting":
            return "closed"
        if self.get_membership(study_id, user_id):
            return "already"
        if len(self.list_members(study_id)) >= int(study.get("capacity") or 99):
            return "full"
        self._put_membership(study_id, user_id, "member", primary=False)
        return "joined"

    def set_primary_study(self, user_id: str, study_id: str) -> None:
        """스터디 채널이 생긴 뒤에 미션을 받을 기본 스터디로 (이미 있으면 그대로)"""
        self.table.update_item(Key={"PK": f"USER#{user_id}", "SK": "PROFILE"},
                               UpdateExpression="SET primaryStudyId = if_not_exists(primaryStudyId, :s)",
                               ExpressionAttributeValues={":s": study_id})

    # ── 인증 기록 ──
    def record_verify(self, user_id: str, day: dt.date, kind: str, meta: dict | None = None) -> bool:
        """하루에 종류별 한 번만 기록. 처음이면 True"""
        try:
            self.table.put_item(Item={"PK": f"USER#{user_id}", "SK": f"VERIFY#{day.isoformat()}#{kind}",
                                      "kind": kind, "date": day.isoformat(), "at": _now(), **(meta or {})},
                                ConditionExpression="attribute_not_exists(SK)")
            return True
        except ClientError as e:
            if _conditional_failed(e):
                return False
            raise

    # ── 직무 면접 질문 (직무별 하루 1개) ──
    def get_job_question(self, job: str, day: dt.date) -> dict | None:
        item = self.table.get_item(Key={"PK": f"JOBQ#{job}", "SK": day.isoformat()}).get("Item")
        return _plain(item["question"]) if item else None

    def save_job_question(self, job: str, day: dt.date, question: dict) -> None:
        self.table.put_item(Item={"PK": f"JOBQ#{job}", "SK": day.isoformat(), "question": question})

    def recent_job_questions(self, job: str, limit: int = 20) -> list[str]:
        res = self.table.query(KeyConditionExpression=Key("PK").eq(f"JOBQ#{job}"), ScanIndexForward=False, Limit=limit)
        return [i["question"]["title"] for i in res.get("Items", [])][::-1]

    # ── 탈퇴 ──
    def delete_user(self, user_id: str, discord_id: str) -> int:
        """사용자의 모든 데이터를 지운다. 스터디장이 나가면 가장 먼저 가입한 사람이 스터디장이 된다.
        지운 항목 수 반환"""
        deleted = 0
        profile = self.get_profile(user_id) or {}
        for st in self.list_user_studies(user_id):
            sid = st["studyId"]
            self.table.delete_item(Key={"PK": f"STUDY#{sid}", "SK": f"MEMBER#{user_id}"})
            deleted += 1
            if st.get("role") == "owner":
                rest = self.list_members(sid)
                if rest and not any(m["role"] == "owner" for m in rest):
                    self.set_member_role(sid, rest[0]["userId"], "owner")
        if profile.get("mailKey"):
            self.table.delete_item(Key={"PK": f"LINK#mail#{profile['mailKey']}", "SK": "LINK"})
            deleted += 1
        if profile.get("githubRepo"):
            link = self.find_github_link(profile["githubRepo"])
            if link and link.get("userId") == user_id:
                self.table.delete_item(Key={"PK": f"LINK#github#{profile['githubRepo']}", "SK": "LINK"})
                deleted += 1
        for item in self._query_all(f"USER#{user_id}", ""):
            self.table.delete_item(Key={"PK": item["PK"], "SK": item["SK"]})
            deleted += 1
        self.table.delete_item(Key={"PK": f"LINK#discord#{discord_id}", "SK": "LINK"})
        return deleted + 1
