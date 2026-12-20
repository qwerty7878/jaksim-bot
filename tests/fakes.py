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
