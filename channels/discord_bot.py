"""봇 토큰으로 부르는 디스코드 REST (채널·포럼·웹훅·고정 메시지 만들기).

채널 웹훅으로는 버튼 달린 메시지, 채널 생성, 포럼 글쓰기를 할 수 없어서 필요하다.
토큰은 SSM Parameter Store(SecureString)에서 콜드 스타트 때 한 번 읽는다. 테스트는 DISCORD_BOT_TOKEN으로 직접 넣는다.

봇 초대 권한: INVITE_PERMISSIONS (채널 관리, 역할 관리, 웹후크 관리, 메시지 보기·보내기·관리, 링크·파일 첨부,
             메시지 기록 보기, 반응 추가, 공개·비공개 스레드 만들기, 스레드 관리, 스레드에서 메시지 보내기)
             초대 주소: https://discord.com/oauth2/authorize?client_id=<앱 ID>&scope=bot+applications.commands&permissions=<값>
"""

import json
import os
import uuid
import urllib.error
import urllib.request

API = "https://discord.com/api/v10"
UA = "DiscordBot (https://github.com/qwerty7878/jaksim-bot, 0.2)"

# 권한 비트
VIEW_CHANNEL = 1 << 10
SEND_MESSAGES = 1 << 11
EMBED_LINKS = 1 << 14
ATTACH_FILES = 1 << 15
READ_HISTORY = 1 << 16
MANAGE_MESSAGES = 1 << 13
MANAGE_WEBHOOKS = 1 << 29
SEND_IN_THREADS = 1 << 38
ADD_REACTIONS = 1 << 6
MANAGE_CHANNELS = 1 << 4
MANAGE_ROLES = 1 << 28
MANAGE_THREADS = 1 << 34
CREATE_PUBLIC_THREADS = 1 << 35
CREATE_PRIVATE_THREADS = 1 << 36
MEMBER_ALLOW = VIEW_CHANNEL | SEND_MESSAGES | READ_HISTORY | ATTACH_FILES | EMBED_LINKS | SEND_IN_THREADS
BOT_ALLOW = MEMBER_ALLOW | MANAGE_MESSAGES | MANAGE_WEBHOOKS | MANAGE_THREADS | CREATE_PRIVATE_THREADS | CREATE_PUBLIC_THREADS
INVITE_PERMISSIONS = (MANAGE_CHANNELS | MANAGE_ROLES | MANAGE_WEBHOOKS | VIEW_CHANNEL | SEND_MESSAGES | MANAGE_MESSAGES
                      | EMBED_LINKS | ATTACH_FILES | READ_HISTORY | ADD_REACTIONS | MANAGE_THREADS
                      | CREATE_PUBLIC_THREADS | CREATE_PRIVATE_THREADS | SEND_IN_THREADS)
ADMINISTRATOR = 1 << 3
MANAGE_GUILD = 1 << 5

TEXT, CATEGORY, FORUM = 0, 4, 15


class DiscordError(Exception):
    def __init__(self, status: int, detail: str = ""):
        super().__init__(f"{status}: {detail}")
        self.status, self.detail = status, detail


_token_cache: dict = {}


def bot_token() -> str | None:
    if os.environ.get("DISCORD_BOT_TOKEN"):
        return os.environ["DISCORD_BOT_TOKEN"]
    name = os.environ.get("DISCORD_BOT_TOKEN_PARAM")
    if not name:
        return None
    if name not in _token_cache:
        import boto3
        _token_cache[name] = boto3.client("ssm").get_parameter(Name=name, WithDecryption=True)["Parameter"]["Value"]
    return _token_cache[name]


def is_admin(permissions: str | int | None) -> bool:
    try:
        p = int(permissions or 0)
    except ValueError:
        return False
    return bool(p & ADMINISTRATOR or p & MANAGE_GUILD)


class BotClient:
    def __init__(self, token: str | None = None, timeout: float = 10.0):
        self.token = token or bot_token()
        if not self.token:
            raise DiscordError(0, "봇 토큰 설정이 없음 (DISCORD_BOT_TOKEN_PARAM)")
        self.timeout = timeout

    def _req(self, method: str, path: str, body: dict | None = None, files: list[tuple[str, bytes, str]] | None = None):
        headers = {"Authorization": f"Bot {self.token}", "User-Agent": UA}
        if files:  # multipart: payload_json + files[n]
            boundary = uuid.uuid4().hex
            parts = [f"--{boundary}\r\nContent-Disposition: form-data; name=\"payload_json\"\r\n"
                     f"Content-Type: application/json\r\n\r\n".encode() + json.dumps(body or {}, ensure_ascii=False).encode()]
            for i, (name, data, mime) in enumerate(files):
                parts.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"files[{i}]\"; filename=\"{name}\"\r\n"
                             f"Content-Type: {mime}\r\n\r\n".encode() + data)
            data = b"\r\n".join(parts) + f"\r\n--{boundary}--\r\n".encode()
            headers["Content-Type"] = f"multipart/form-data; boundary={boundary}"
        else:
            data = json.dumps(body, ensure_ascii=False).encode() if body is not None else None
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(f"{API}{path}", data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as res:
                raw = res.read()
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as e:
            detail = e.read().decode(errors="replace")[:300]
            print(json.dumps({"level": "warn", "discord": e.code, "path": path, "body": detail}, ensure_ascii=False))
            raise DiscordError(e.code, detail)

    # ── 채널 ──
    def create_channel(self, guild_id: str, name: str, kind: int = TEXT, parent_id: str | None = None,
                       overwrites: list[dict] | None = None, topic: str | None = None,
                       tags: list[dict] | None = None) -> dict:
        body = {"name": name, "type": kind}
        if parent_id:
            body["parent_id"] = parent_id
        if overwrites is not None:
            body["permission_overwrites"] = overwrites
        if topic:
            body["topic"] = topic
        if tags:
            body["available_tags"] = tags
        return self._req("POST", f"/guilds/{guild_id}/channels", body)

    def get_channel(self, channel_id: str) -> dict:
        return self._req("GET", f"/channels/{channel_id}")

    def edit_channel(self, channel_id: str, **fields) -> dict:
        return self._req("PATCH", f"/channels/{channel_id}", fields)

    def create_webhook(self, channel_id: str, name: str = "작심삼백일") -> str:
        w = self._req("POST", f"/channels/{channel_id}/webhooks", {"name": name})
        return f"https://discord.com/api/webhooks/{w['id']}/{w['token']}"

    # ── 역할 ──
    def create_role(self, guild_id: str, name: str, color: int = 0) -> dict:
        return self._req("POST", f"/guilds/{guild_id}/roles", {"name": name, "color": color, "mentionable": False,
                                                                 "permissions": "0"})

    def add_role(self, guild_id: str, user_id: str, role_id: str) -> None:
        self._req("PUT", f"/guilds/{guild_id}/members/{user_id}/roles/{role_id}")

    def remove_role(self, guild_id: str, user_id: str, role_id: str) -> None:
        self._req("DELETE", f"/guilds/{guild_id}/members/{user_id}/roles/{role_id}")

    # ── 비공개 스레드 (내 미션방) ──
    def create_private_thread(self, channel_id: str, name: str) -> dict:
        return self._req("POST", f"/channels/{channel_id}/threads",
                         {"name": name[:100], "type": 12, "invitable": False, "auto_archive_duration": 10080})

    def add_thread_member(self, thread_id: str, user_id: str) -> None:
        self._req("PUT", f"/channels/{thread_id}/thread-members/{user_id}")

    # ── 메시지 ──
    def send(self, channel_id: str, payload: dict) -> dict:
        return self._req("POST", f"/channels/{channel_id}/messages", payload)

    def edit_message(self, channel_id: str, message_id: str, payload: dict) -> dict:
        return self._req("PATCH", f"/channels/{channel_id}/messages/{message_id}", payload)

    def dm_channel(self, user_id: str) -> str:
        """그 사용자와의 DM 채널 ID (이미 있으면 같은 채널을 돌려준다)"""
        return self._req("POST", "/users/@me/channels", {"recipient_id": user_id})["id"]

    def pin(self, channel_id: str, message_id: str) -> None:
        self._req("PUT", f"/channels/{channel_id}/pins/{message_id}")

    def start_forum_post(self, forum_id: str, title: str, message: dict, tag_ids: list[str],
                         file: tuple[str, bytes, str] | None = None) -> dict:
        """포럼에 글(스레드) 만들기. 반환된 dict의 id = 스레드 ID = 첫 메시지 ID"""
        body = {"name": title[:100], "message": dict(message), "applied_tags": tag_ids[:5]}
        if file:
            body["message"]["attachments"] = [{"id": 0, "filename": file[0]}]
            return self._req("POST", f"/channels/{forum_id}/threads", body, files=[file])
        return self._req("POST", f"/channels/{forum_id}/threads", body)


def private_overwrites(guild_id: str, bot_id: str, member_ids: list[str]) -> list[dict]:
    """@everyone(역할 ID = 서버 ID)은 못 보고, 봇과 멤버만 보는 채널"""
    return ([{"id": guild_id, "type": 0, "allow": "0", "deny": str(VIEW_CHANNEL)},
             {"id": bot_id, "type": 1, "allow": str(BOT_ALLOW), "deny": "0"}] +
            [{"id": m, "type": 1, "allow": str(MEMBER_ALLOW), "deny": "0"} for m in member_ids])
