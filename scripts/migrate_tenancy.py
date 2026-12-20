"""한 번만 실행: 스터디 기능 이전에 등록한 사용자를 디스코드 서버의 스터디로 옮긴다.

  python3 scripts/migrate_tenancy.py --guild-id <디스코드 서버 ID>            # 미리보기 (바꾸지 않음)
  python3 scripts/migrate_tenancy.py --guild-id <디스코드 서버 ID> --apply    # 실제 반영

- 스터디가 없는 사용자만 옮긴다. 여러 번 실행해도 결과는 같다.
- 가장 먼저 가입한 사람(가입일 순)이 스터디장이 된다.
- 프로필에 시간대(Asia/Seoul)·요금제(free)가 없으면 넣는다.
서버 ID: 디스코드 설정 → 고급 → 개발자 모드 켜기 → 서버 이름 우클릭 → 서버 ID 복사
"""

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.repo import DEFAULT_PLAN, DEFAULT_TIMEZONE, Repo  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--guild-id", required=True)
    ap.add_argument("--table", default=os.environ.get("TABLE_NAME", "daily-study-bot"))
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    repo = Repo(args.table)
    profiles = sorted(repo.list_profiles(), key=lambda p: p.get("updatedAt", ""))
    todo = [p for p in profiles if not repo.list_user_studies(p["userId"])]
    print(f"전체 {len(profiles)}명, 옮길 사람 {len(todo)}명")
    for p in todo:
        print(f"  - 디스코드 {p.get('discordId')} (백준 {p.get('bojHandle')})")
    if not args.apply:
        print("미리보기만 했어요. 반영하려면 --apply 를 붙이세요.")
        return
    for p in todo:
        repo.table.update_item(
            Key={"PK": f"USER#{p['userId']}", "SK": "PROFILE"},
            UpdateExpression="SET #tz = if_not_exists(#tz, :tz), #plan = if_not_exists(#plan, :plan)",
            ExpressionAttributeNames={"#tz": "timezone", "#plan": "plan"},
            ExpressionAttributeValues={":tz": DEFAULT_TIMEZONE, ":plan": DEFAULT_PLAN},
        )
        study, role, _ = repo.join_study_for_guild(args.guild_id, p["userId"])
        print(f"  ✓ {p.get('discordId')} → 스터디 {study['studyId'][:8]} ({role})")
    print("완료")


if __name__ == "__main__":
    main()
