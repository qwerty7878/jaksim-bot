"""슬래시 명령을 테스트 서버에 등록한다.

서버(guild) 단위로 등록하면 즉시 반영된다. 전체(global) 등록은 반영이 느리니
개발 중에는 서버 단위로 쓴다.

필요한 환경변수:
  DISCORD_APP_ID     디스코드 Developer Portal > General Information > Application ID
  DISCORD_BOT_TOKEN  디스코드 Developer Portal > Bot > Token
  DISCORD_GUILD_ID   테스트 서버 ID (디스코드 설정 > 고급 > 개발자 모드 켜고 서버 우클릭 > ID 복사)

실행: python scripts/register_commands.py
"""

import json
import os
import urllib.request

STRING = 3  # 디스코드 옵션 타입: 문자열

COMMANDS = [
    {"name": "시작", "description": "작심삼백일 시작하기: 백준 아이디·목표·연동을 버튼으로 설정해요", "type": 1},
    {"name": "확인", "description": "지금 바로 solved.ac·노션을 다시 확인해서 오늘 미션을 체크해요", "type": 1},
    {
        "name": "인증",
        "description": "기상·스크랩·스터디모임 인증 (AI가 확인한 뒤 인증 포럼에 올라가요)",
        "type": 1,
        "options": [
            {"name": "종류", "description": "무엇을 인증할까요?", "type": STRING, "required": True,
             "choices": [{"name": "⏰ 기상", "value": "wake"}, {"name": "🏃 운동", "value": "exercise"},
                         {"name": "📰 스크랩", "value": "scrap"}, {"name": "📮 1일1지원", "value": "apply"},
                         {"name": "📜 자격증 공부", "value": "cert"}, {"name": "👥 스터디모임", "value": "meetup"}]},
            {"name": "사진", "description": "기상·운동·지원·자격증·모임: 인증 사진", "type": 11, "required": False},
            {"name": "링크", "description": "스크랩: 기사·블로그 주소", "type": STRING, "required": False},
            {"name": "내용", "description": "스크랩: 3줄 이상 요약", "type": STRING, "required": False, "max_length": 1500},
        ],
    },
    {"name": "설정", "description": "알고리즘·SQL·면접 개수, 기본 습관, 기상 시각, 혼자 하기(DM)를 정해요", "type": 1},
    {
        "name": "자격증",
        "description": "접수·시험·발표 디데이를 알려 주고 시험 14일 전부터 공부 미션이 생겨요 (비우면 내 목록)",
        "type": 1,
        "options": [
            {"name": "종목", "description": "공식 일정이 들어 있는 시험", "type": STRING, "required": False,
             "choices": [{"name": "정보처리기사", "value": "정보처리기사"},
                         {"name": "정보처리산업기사", "value": "정보처리산업기사"},
                         {"name": "한국사능력검정 심화", "value": "한능검 심화"},
                         {"name": "한국사능력검정 기본", "value": "한능검 기본"}]},
            {"name": "회차", "description": "기사 1~3, 한능검 82~86 (비우면 가장 가까운 회차)", "type": 4,
             "required": False, "min_value": 1, "max_value": 99},
            {"name": "실기만", "description": "필기 면제라 실기만 볼 때", "type": 5, "required": False},
            {"name": "이름", "description": "목록에 없는 시험 이름 (직접 넣기·삭제할 때)", "type": STRING,
             "required": False, "max_length": 40},
            {"name": "시험일", "description": "직접 넣기: 시험일 · 기사 필기: 접수한 내 시험일 (예: 2027-02-20)", "type": STRING, "required": False, "max_length": 10},
            {"name": "접수시작", "description": "접수 시작일 (전날 알려 드려요)", "type": STRING, "required": False,
             "max_length": 10},
            {"name": "발표일", "description": "직접 넣기: 합격자 발표일", "type": STRING, "required": False,
             "max_length": 10},
            {"name": "삭제", "description": "이 자격증 지우기", "type": 5, "required": False},
        ],
    },
    {
        "name": "허브설정",
        "description": "(관리자) 이 서버에 시작 채널·스터디 모집·인증 포럼을 자동으로 만들어요",
        "type": 1,
        "default_member_permissions": "32",
    },
    {"name": "ping", "description": "봇 연결 상태를 확인해요", "type": 1},
    {
        "name": "등록",
        "description": "백준 아이디를 등록하고 문제 추천 기준을 정해요",
        "type": 1,
        "options": [
            {
                "name": "백준아이디",
                "description": "solved.ac에 연동된 백준 아이디",
                "type": STRING,
                "required": True,
            },
            {
                "name": "기준티어",
                "description": "추천 기준 티어 (예: s3, g5). 비우면 solved.ac 티어를 써요",
                "type": STRING,
                "required": False,
            },
        ],
    },
    {
        "name": "면접답변",
        "description": "오늘의 면접 질문에 답하면 AI가 채점해요 (70점 이상 통과)",
        "type": 1,
        "options": [{
            "name": "종류", "description": "어떤 질문에 답할지", "type": STRING, "required": True,
            "choices": [
                {"name": "🙋 인성", "value": "personality"},
                {"name": "📘 CS 기본", "value": "cs_basic"},
                {"name": "🚀 CS 심화", "value": "cs_advanced"},
                {"name": "💼 직무 면접", "value": "job"},
            ],
        }],
    },
    {
        "name": "깃허브",
        "description": "백준허브 저장소를 연결해서 푼 문제를 자동으로 체크해요",
        "type": 1,
        "options": [
            {
                "name": "저장소",
                "description": "아이디/저장소이름 또는 깃허브 주소 (예: qwerty7878/Algorithm)",
                "type": STRING,
                "required": True,
            },
        ],
    },
    {
        "name": "스터디",
        "description": "이 서버 스터디의 내 역할·인원을 보고, 스터디장은 알림 채널을 바꿔요",
        "type": 1,
        "options": [{
            "name": "채널웹훅", "type": STRING, "required": False,
            "description": "알림을 보낼 채널의 웹후크 주소 (스터디장·운영진만, '해제'로 기본 채널)",
        }],
    },
    {
        "name": "탈퇴",
        "description": "내 기록을 모두 지우고 탈퇴해요 (되돌릴 수 없어요)",
        "type": 1,
        "options": [{"name": "확인", "description": "탈퇴라고 입력", "type": STRING, "required": True}],
    },
    {
        "name": "지원",
        "description": "노션 지원 현황을 보여 주고 오늘 미션의 지원 항목을 갱신해요",
        "type": 1,
    },
    {
        "name": "메일연결",
        "description": "지메일의 지원 완료·전형 결과 메일로 노션 지원 현황을 자동 기록해요",
        "type": 1,
    },
    {
        "name": "지원설정",
        "description": "노션 지원 현황 DB를 연결하고 하루 지원 목표를 정해요",
        "type": 1,
        "options": [
            {"name": "db주소", "description": "노션 지원 현황 DB 링크 (DB 페이지 → 링크 복사)", "type": STRING,
             "required": False},
            {"name": "하루목표", "description": "하루에 지원할 회사 수 (0이면 끄기, 최대 5)", "type": 4,
             "required": False, "min_value": 0, "max_value": 5},
        ],
    },
    {
        "name": "스크랩설정",
        "description": "노션 기사 스크랩 DB를 만들거나 연결해요 (쓰면 스크랩 습관 자동 체크)",
        "type": 1,
        "options": [
            {"name": "db주소", "description": "이미 쓰는 스크랩 DB 링크 (비우면 지원 현황 옆에 새로 만들어요)",
             "type": STRING, "required": False},
        ],
    },
]


def main() -> None:
    app_id = os.environ["DISCORD_APP_ID"]
    token = os.environ["DISCORD_BOT_TOKEN"]
    guild_id = os.environ["DISCORD_GUILD_ID"]

    url = f"https://discord.com/api/v10/applications/{app_id}/guilds/{guild_id}/commands"
    req = urllib.request.Request(
        url,
        data=json.dumps(COMMANDS).encode(),
        method="PUT",
        headers={
            "Authorization": f"Bot {token}",
            "Content-Type": "application/json",
            "User-Agent": "daily-study-bot (https://github.com, 0.1)",
        },
    )
    with urllib.request.urlopen(req) as res:
        registered = json.loads(res.read())
    print("등록된 명령:", ", ".join("/" + c["name"] for c in registered))


if __name__ == "__main__":
    main()
