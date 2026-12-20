"""테스트용 가짜 저장소에 섞어 쓰는 스터디·한도·중복 방지 기능"""


class TenancyFake:
    ai_limit_override = None  # 숫자를 넣으면 그만큼만 AI 호출 허용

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

    def set_home_guild(self, uid, g):
        self.users[uid].setdefault("homeGuildId", g)

    def add_points(self, uid, n):
        self.users[uid]["points"] = self.users[uid].get("points", 0) + n
        return self.users[uid]["points"]

    def get_guild_config(self, g):
        return self.cfg.get(g)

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
