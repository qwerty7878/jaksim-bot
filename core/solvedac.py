"""solved.ac 공식 API v4 클라이언트 (표준 라이브러리만 사용).

- 모든 요청에 앱 자격증명 헤더(x-client-id, x-client-secret)가 필요하다.
  backstage.solved.ac/developer/apps 에서 앱을 등록해 발급받는다.
- 로그인 없는(앱 권한) 문제 검색은 검색어 100자·8항 제한이 있다.
- 요청 한도: 호출자별 600유닛, 초당 2유닛 충전. 문제 검색은 3유닛.
- solved.ac가 여러 저지를 다루므로 '백준 아이디'와 'solved.ac 핸들'이 다를 수 있다.
"""

import json
import os
import urllib.error
import urllib.parse
import urllib.request

BASE = "https://solved.ac/api/v4"
BOJ_OJ_ID = os.environ.get("SOLVEDAC_BOJ_OJ_ID", "boj")  # /api/v4/judges 로 확인한 백준의 ojId
NO_MATCH = "No problem matches the query."  # random-problem에 맞는 문제가 없을 때 404 본문


class SolvedAcError(Exception):
    """code: not_found | unauthorized | rate_limited | network | http_<상태코드>"""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(code)
        self.code = code
        self.detail = detail


class SolvedAcClient:
    def __init__(self, client_id: str | None = None, client_secret: str | None = None, timeout: float = 5.0):
        self.client_id = client_id or os.environ.get("SOLVEDAC_CLIENT_ID", "")
        self.client_secret = client_secret or os.environ.get("SOLVEDAC_CLIENT_SECRET", "")
        self.timeout = timeout

    # ── 공통 요청 ──
    def _get(self, path: str, params: dict | None = None, quiet_404: str | None = None) -> dict:
        url = f"{BASE}{path}"
        if params:
            url += "?" + urllib.parse.urlencode(params)
        req = urllib.request.Request(url, headers={
            "Accept": "application/json",
            "User-Agent": "daily-study-bot/0.2",
            "x-client-id": self.client_id,
            "x-client-secret": self.client_secret,
        })
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as res:
                return json.loads(res.read())
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace")[:300]
            code = {404: "not_found", 401: "unauthorized", 403: "unauthorized", 429: "rate_limited"}.get(e.code, f"http_{e.code}")
            # 원인 파악용 로그 (비밀값은 찍지 않는다). quiet_404 문구가 든 404는 정상 결과라 남기지 않는다
            if not (quiet_404 and e.code == 404 and quiet_404 in body):
                print(json.dumps({"level": "warn", "solvedac": path, "status": e.code, "body": body}, ensure_ascii=False))
            raise SolvedAcError(code, body) from e
        except (urllib.error.URLError, TimeoutError) as e:
            print(json.dumps({"level": "warn", "solvedac": path, "error": repr(e)}))
            raise SolvedAcError("network", repr(e)) from e

    # ── 사용자 ──
    def resolve_handle(self, boj_id: str) -> str | None:
        """백준 아이디 -> 그 계정을 연동한 solved.ac 핸들. 연동 안 됐으면 None"""
        try:
            data = self._get(f"/users/by-judge/{urllib.parse.quote(BOJ_OJ_ID)}/{urllib.parse.quote(boj_id)}")
            return data.get("handle")
        except SolvedAcError as e:
            if e.code == "not_found":
                return None
            raise

    def get_user(self, handle: str) -> dict:
        return self._get(f"/users/{urllib.parse.quote(handle)}", {"lang": "ko"})

    def lookup_user(self, boj_id: str) -> dict | None:
        """백준 아이디로 solved.ac 사용자 찾기. {handle, level} 또는 None

        대부분은 solved.ac 핸들이 백준 아이디와 같아서 먼저 그대로 조회하고(요청 1번),
        없을 때만 백준 연동 정보로 핸들을 찾아 다시 조회한다(디스코드 3초 제한 대비).
        """
        for handle in (boj_id, None):
            if handle is None:
                handle = self.resolve_handle(boj_id)
                if not handle or handle == boj_id:
                    return None
            try:
                user = self.get_user(handle)
                return {"handle": user["handle"], "level": int(user.get("tier") or 0)}
            except SolvedAcError as e:
                if e.code != "not_found":
                    raise
        return None

    # ── 문제 ──
    def random_problem(self, query: str) -> dict | None:
        """검색어에 맞는 문제 하나를 무작위로. 없으면 None"""
        try:
            return normalize_problem(self._get("/search/random-problem", {"q": query}))
        except SolvedAcError as e:
            if e.code == "not_found":
                return None
            raise

    def has_solved(self, handle: str, problem_id: int) -> bool:
        """solved.ac 기준으로 그 사람이 이 문제를 맞혔는지 (깃허브 없이 자동 확인용)"""
        # v4에는 /search/problem이 없어 조건에 맞는 문제가 있는지 random-problem으로 본다 (안 풀었으면 NO_MATCH 404)
        try:
            data = self._get("/search/random-problem", {"q": f"@{handle} id:{int(problem_id)}"}, quiet_404=NO_MATCH)
        except SolvedAcError as e:
            if e.code == "not_found" and NO_MATCH in e.detail:
                return False
            raise
        return int(data.get("problemId") or 0) == int(problem_id)

    def analyze(self, query: str) -> list[dict]:
        """검색어 문법 진단 (검색은 하지 않음)"""
        return self._get("/search/analyze", {"q": query}).get("diagnostics", [])

    def judges(self) -> list[dict]:
        return self._get("/judges").get("judges", [])


def normalize_problem(p: dict) -> dict:
    """v4 문제 객체 -> {id(백준 번호), title, level}"""
    boj_number = next(
        (j.get("problemId") for j in p.get("judgeIds", []) if j.get("ojId") == BOJ_OJ_ID),
        p.get("problemId"),
    )
    titles = p.get("titles", [])
    title = (
        next((t["title"] for t in titles if t.get("language") == "ko"), None)
        or next((t["title"] for t in titles if t.get("isOriginal")), None)
        or (titles[0]["title"] if titles else "")
    )
    return {"id": int(boj_number), "title": title, "level": int(p.get("level") or 0)}
