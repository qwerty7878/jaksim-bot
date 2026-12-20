"""solved.ac v4 연결 점검 (로컬에서 실행).

필요한 환경변수: SOLVEDAC_CLIENT_ID, SOLVEDAC_CLIENT_SECRET
실행: python scripts/check_solvedac.py 내백준아이디

출력에는 비밀값이 나오지 않으니 그대로 공유해도 된다.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.recommend import build_query  # noqa: E402
from core.solvedac import SolvedAcClient, SolvedAcError  # noqa: E402


def main() -> None:
    if len(sys.argv) < 2:
        print("사용법: python scripts/check_solvedac.py 내백준아이디")
        return
    boj_id = sys.argv[1]
    c = SolvedAcClient()
    if not c.client_id or not c.client_secret:
        print("SOLVEDAC_CLIENT_ID / SOLVEDAC_CLIENT_SECRET 환경변수를 먼저 설정하세요.")
        return

    print("1) 백준 저지 정보")
    for j in c.judges():
        if "baekjoon" in (j.get("name", "") + j.get("homepageUrl", "")).lower() or j.get("id") in ("boj", "acmicpc"):
            print(f"   id={j.get('id')} name={j.get('name')} prefix={j.get('prefix')} aliases={j.get('aliases')}")

    print("2) 사용자 찾기")
    try:
        print("   by-judge 핸들:", c.resolve_handle(boj_id))
        user = c.lookup_user(boj_id)
        print("   결과:", user)
    except SolvedAcError as e:
        print("   실패:", e.code, e.detail)
        return
    if not user:
        print("   solved.ac 계정을 찾지 못함")
        return

    print("3) 검색어 진단")
    q = build_query(user["handle"], 7, 8)
    print("   검색어:", q)
    for d in c.analyze(q):
        print("   진단:", d.get("severity"), d.get("code"), d.get("message"))

    print("4) 무작위 문제")
    try:
        print("  ", c.random_problem(q))
    except SolvedAcError as e:
        print("   실패:", e.code, e.detail)


if __name__ == "__main__":
    main()
