"""테스트용 가짜 저장소에 섞어 쓰는 스터디·한도·중복 방지 기능"""
import copy


class TenancyFake:
    ai_limit_override = None  # 숫자를 넣으면 그만큼만 AI 호출 허용

    def save_weak(self, uid, key, item, due):
        w = self.__dict__.setdefault("weak", {})
        prev = w.get((uid, key), {})
        w[(uid, key)] = {"item": item, "due": due.isoformat(), "tries": prev.get("tries", 0) + 1}

    def due_weak(self, uid, day):
        w = self.__dict__.get("weak", {})
        return sorted([v for (u, _), v in w.items() if u == uid and v["due"] <= day.isoformat()], key=lambda v: v["due"])

    def clear_weak(self, uid, key):
        self.__dict__.get("weak", {}).pop((uid, key), None)

    def set_profile_fields(self, uid, **fields):
        if hasattr(self, "users") and uid in self.users:
            self.users[uid].update(fields)
        else:
            self.profile.update(fields)

    def save_apply_day(self, uid, page_id, day):
        self.__dict__.setdefault("_apply_days", {})[(uid, page_id)] = day

    def get_apply_days(self, uid):
        return {p: d for (u, p), d in self.__dict__.get("_apply_days", {}).items() if u == uid}

    def list_studies(self):
        return getattr(self, "_studies", [])

    def list_members(self, study_id):
        return getattr(self, "_members", {}).get(study_id, [])

    def get_study(self, study_id):
        return next((s for s in self.list_studies() if s["studyId"] == study_id), None)

    def consume_ai_quota(self, user_id, day, limit, attr="aiCalls"):
        self._ai = getattr(self, "_ai", 0) + 1
        cap = self.ai_limit_override if self.ai_limit_override is not None else limit
        return self._ai <= cap

    def record_verify(self, user_id, day, kind, meta=None):
        seen = self.__dict__.setdefault("_verifies", set())
        if (user_id, day, kind) in seen:
            return False
        seen.add((user_id, day, kind))
        return True

    def add_points(self, user_id, n):
        self.__dict__["_points"] = self.__dict__.get("_points", 0) + n
        return self._points

    def get_guild_config(self, guild_id):
        return None

    def set_mission_item(self, user_id, day, index, item_id, fields):
        """Repo.set_mission_item 흉내: 지금 저장된 미션을 다시 읽어 그 항목만 고친다"""
        mission = self.get_mission(user_id, day)
        items = [dict(it) for it in mission["items"]]
        if not (0 <= index < len(items)) or items[index].get("id") != item_id:
            return False
        items[index].update(fields)
        self.update_mission_items(user_id, day, items)
        return True

    def refund_ai_quota(self, user_id, day, attr="aiCalls"):
        self.__dict__["_ai"] = max(0, self.__dict__.get("_ai", 0) - 1)

    def release(self, key):
        self.__dict__.setdefault("_claimed", set()).discard(key)

    def claim_once(self, key, ttl_days=7):
        seen = self.__dict__.setdefault("_claimed", set())
        if key in seen:
            return False
        seen.add(key)
        return True


class HubRepoFake(TenancyFake):
    """허브·인증 테스트용 메모리 저장소 (실제 Repo와 같은 메서드 이름)"""

    def __init__(self):
        self.users, self.links, self.studies, self.members, self.recruit = {}, {}, {}, {}, {}
        self.cfg, self.verifies, self.missions, self.jobq = {}, set(), {}, {}
        self._n = 0

    def _id(self, p):
        self._n += 1
        return f"{p}{self._n}"

    def get_library(self, gid):
        return copy.deepcopy(getattr(self, "library", {}).get(gid, {}))

    def save_library(self, gid, posts):
        self.library = {**getattr(self, "library", {}), gid: copy.deepcopy(posts)}

    def find_user_id_by_discord(self, d):
        return self.links.get(d)

    def ensure_user(self, d):
        if d not in self.links:
            uid = self._id("u")
            self.links[d] = uid
            self.users[uid] = {"userId": uid, "discordId": d}
        return self.links[d]

    def get_profile(self, uid):
        return self.users.get(uid)

    def set_job(self, uid, job):
        self.users[uid]["job"] = job

    def set_profile_fields(self, uid, **fields):
        self.users[uid].update(fields)

    def set_settings(self, uid, settings):
        self.users[uid]["settings"] = settings

    def set_solo(self, uid, solo):
        self.users[uid]["solo"] = solo

    def set_certs(self, uid, certs):
        self.users[uid]["certs"] = certs

    def set_home_guild(self, uid, g):
        self.users[uid].setdefault("homeGuildId", g)

    def add_points(self, uid, n):
        self.users[uid]["points"] = self.users[uid].get("points", 0) + n
        return self.users[uid]["points"]

    def get_guild_config(self, g):
        return self.cfg.get(g)

    def list_guild_configs(self):
        return [{**c, "guildId": g} for g, c in self.cfg.items()]

    def save_feed_item(self, iid, title, url, source):
        self.__dict__.setdefault("feed", {})[iid] = {"title": title, "url": url, "source": source}

    def get_feed_item(self, iid):
        return self.__dict__.get("feed", {}).get(iid)

    def save_guild_config(self, g, cfg):
        self.cfg[g] = dict(cfg)

    def create_hub_study(self, g, owner, fields):
        sid = self._id("s")
        self.studies[sid] = {"studyId": sid, "guildId": g, "mode": "hub", "status": "recruiting",
                             "ownerId": owner, "createdAt": str(self._n), **fields}
        self.recruit.setdefault((g, fields["family"]), []).append(sid)
        self.members[sid] = [{"userId": owner, "role": "owner", "joinedAt": "0"}]
        return dict(self.studies[sid])

    def get_study(self, sid):
        return dict(self.studies[sid]) if sid in self.studies else None

    def update_study(self, sid, **f):
        self.studies[sid].update(f)

    def close_recruit(self, g, fam, sid):
        self.recruit.get((g, fam), []).remove(sid)

    def list_recruiting(self, g, fam):
        return [self.get_study(s) for s in self.recruit.get((g, fam), []) if self.studies[s]["status"] == "recruiting"]

    def list_members(self, sid):
        return list(self.members.get(sid, []))

    def get_membership(self, sid, uid):
        return next((m for m in self.members.get(sid, []) if m["userId"] == uid), None)

    def join_hub_study(self, sid, uid):
        st = self.studies.get(sid)
        if not st or st["status"] != "recruiting":
            return "closed"
        if self.get_membership(sid, uid):
            return "already"
        if len(self.members[sid]) >= int(st.get("capacity") or 99):
            return "full"
        self.members[sid].append({"userId": uid, "role": "member", "joinedAt": str(len(self.members[sid]))})
        return "joined"

    def set_primary_study(self, uid, sid):
        self.users[uid].setdefault("primaryStudyId", sid)

    def list_studies(self):
        return [dict(s) for s in self.studies.values()]

    def list_profiles(self):
        return [dict(u) for u in self.users.values()]

    def record_verify(self, uid, day, kind, meta=None):
        key = (uid, day, kind)
        if key in self.verifies:
            return False
        self.verifies.add(key)
        return True

    def get_mission(self, uid, day):
        return self.missions.get((uid, day))

    def update_mission_items(self, uid, day, items):
        self.missions[(uid, day)]["items"] = items

    def get_job_question(self, job, day):
        return self.jobq.get((job, day))

    def save_job_question(self, job, day, q):
        self.jobq[(job, day)] = q

    def recent_job_questions(self, job, limit=20):
        return [q["title"] for (j, _), q in self.jobq.items() if j == job]


class FakeBot:
    """디스코드 REST 호출을 기록만 한다"""

    def __init__(self):
        self.calls, self._n = [], 100

    def _id(self):
        self._n += 1
        return str(self._n)

    def create_channel(self, guild_id, name, kind=0, parent_id=None, overwrites=None, topic=None, tags=None):
        ch = {"id": self._id(), "name": name, "type": kind, "parent_id": parent_id, "overwrites": overwrites}
        if tags:
            ch["available_tags"] = [{"id": self._id(), "name": t["name"]} for t in tags]
        self.calls.append(("create_channel", ch))
        return ch

    def send(self, channel_id, payload):
        self.calls.append(("send", channel_id, payload))
        return {"id": self._id()}

    def pin(self, c, m):
        self.calls.append(("pin", c, m))

    def start_forum_post(self, forum_id, title, message, tag_ids, file=None):
        pid = self._id()
        self.calls.append(("post", forum_id, title, message, tag_ids, file))
        return {"id": pid}

    def edit_message(self, c, m, payload):
        self.calls.append(("edit_message", c, m, payload))

    tags = [{"id": "T1", "name": "기술블로그", "emoji_name": "📰"}]  # 포럼에 이미 있는 태그

    def get_channel(self, c):
        return {"id": c, "available_tags": self.tags}

    def edit_channel(self, c, **f):
        self.calls.append(("edit_channel", c, f))
        return {"id": c, "available_tags": [{"id": self._id(), **t} for t in f.get("available_tags") or []]}

    def create_webhook(self, c, name="x"):
        self.calls.append(("webhook", c))
        return f"https://discord.com/api/webhooks/{c}/tok"

    def create_role(self, guild_id, name, color=0):
        r = {"id": self._id(), "name": name}
        self.calls.append(("create_role", r))
        return r

    def add_role(self, g, u, r):
        self.calls.append(("add_role", u, r))

    def remove_role(self, g, u, r):
        self.calls.append(("remove_role", u, r))

    def create_private_thread(self, channel_id, name):
        t = {"id": self._id(), "name": name, "parent_id": channel_id}
        self.calls.append(("thread", t))
        return t

    def add_thread_member(self, t, u):
        self.calls.append(("thread_member", t, u))

    def of(self, name):
        return [c for c in self.calls if c[0] == name]
