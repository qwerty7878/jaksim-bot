"""노션 API 최소 클라이언트 (CS 질문 DB 읽기). 채널과 무관.

준비: notion.so/profile/integrations 에서 내부 통합을 만들고,
      CS 질문 DB(와 지원 현황 DB) 페이지의 '연결'에 그 통합을 추가해야 읽을 수 있다.
"""

import json
import os
import urllib.error
import urllib.request

API = "https://api.notion.com/v1"
VERSION = "2022-06-28"


class NotionError(Exception):
    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code}: {detail}")
        self.code, self.detail = code, detail


class NotionClient:
    def __init__(self, token: str | None = None, timeout: float = 8.0):
        self.token = token or os.environ["NOTION_TOKEN"]
        self.timeout = timeout

    def _req(self, method: str, path: str, body: dict | None = None) -> dict:
        req = urllib.request.Request(
            f"{API}{path}", method=method,
            data=json.dumps(body).encode() if body is not None else None,
            headers={"Authorization": f"Bearer {self.token}", "Notion-Version": VERSION,
                     "Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as res:
                return json.loads(res.read())
        except urllib.error.HTTPError as e:
            detail = e.read().decode(errors="replace")[:300]
            print(json.dumps({"level": "warn", "notion": e.code, "path": path, "body": detail}, ensure_ascii=False))
            code = {401: "unauthorized", 403: "forbidden", 404: "not_shared", 429: "rate_limited"}.get(e.code, f"http_{e.code}")
            if e.code == 400 and "validation" in detail:
                code = "validation"  # 예: 상태 옵션에 없는 값
            raise NotionError(code, detail)
        except (urllib.error.URLError, TimeoutError) as e:
            raise NotionError("network", repr(e))

    def query_all(self, database_id: str, body: dict | None = None) -> list[dict]:
        body, out = dict(body or {}), []
        while True:
            res = self._req("POST", f"/databases/{database_id}/query", {**body, "page_size": 100})
            out += res.get("results", [])
            if not res.get("has_more"):
                return out
            body["start_cursor"] = res["next_cursor"]

    def get_database(self, database_id: str) -> dict:
        return self._req("GET", f"/databases/{database_id}")

    # ── 쓰기 (통합에 '콘텐츠 삽입·업데이트' 권한이 있어야 한다) ──
    def create_database(self, parent_page_id: str, title: str, properties: dict) -> dict:
        return self._req("POST", "/databases", {"parent": {"type": "page_id", "page_id": parent_page_id},
                                                "title": [{"type": "text", "text": {"content": title}}],
                                                "properties": properties})

    def update_database(self, database_id: str, properties: dict) -> dict:
        """속성 추가 (이미 같은 이름·종류가 있으면 그대로)"""
        return self._req("PATCH", f"/databases/{database_id}", {"properties": properties})

    def create_page(self, database_id: str, properties: dict) -> dict:
        return self._req("POST", "/pages", {"parent": {"database_id": database_id}, "properties": properties})

    def update_page(self, page_id: str, properties: dict) -> dict:
        return self._req("PATCH", f"/pages/{page_id}", {"properties": properties})

    def append_text(self, block_id: str, text: str) -> dict:
        return self._req("PATCH", f"/blocks/{block_id}/children", {"children": [
            {"object": "block", "type": "paragraph",
             "paragraph": {"rich_text": [{"type": "text", "text": {"content": text[:1900]}}]}}]})

    def children(self, block_id: str) -> list[dict]:
        out, cursor = [], None
        while True:
            q = f"?page_size=100" + (f"&start_cursor={cursor}" if cursor else "")
            res = self._req("GET", f"/blocks/{block_id}/children{q}")
            out += res.get("results", [])
            if not res.get("has_more"):
                return out
            cursor = res["next_cursor"]


def plain(rich: list[dict] | None) -> str:
    return "".join(r.get("plain_text", "") for r in (rich or []))


def prop_value(page: dict, name: str):
    p = (page.get("properties") or {}).get(name) or {}
    t = p.get("type")
    if t in ("title", "rich_text"):
        return plain(p.get(t))
    if t == "number":
        return p.get("number")
    if t == "select":
        return (p.get("select") or {}).get("name")
    if t == "checkbox":
        return p.get("checkbox")
    if t == "status":
        return (p.get("status") or {}).get("name")
    if t == "date":
        return (p.get("date") or {}).get("start")
    if t == "url":
        return p.get("url")
    return None


def database_id_from(text: str) -> str | None:
    """노션 DB 주소나 ID에서 32자리 ID를 뽑는다 (하이픈 유무 상관없이)"""
    import re
    m = re.search(r"([0-9a-f]{8}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{12})", (text or "").lower())
    if not m:
        return None
    h = m.group(1).replace("-", "")
    return f"{h[:8]}-{h[8:12]}-{h[12:16]}-{h[16:20]}-{h[20:]}"


def block_text(block: dict) -> str:
    t = block.get("type")
    return plain((block.get(t) or {}).get("rich_text"))
