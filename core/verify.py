"""깃허브 없이 하는 자동 확인 (solved.ac '맞은 문제'). 채널 무관.

깃허브(백준허브)를 연결한 사람은 커밋 웹훅으로 바로 체크되므로 여기서는 verifier가 solvedac인 항목만 본다.
노션은 변경을 알려 주지 않고 solved.ac도 푼 순간을 알려 주지 않으므로
밤 리마인드 전 · 자정 판정 전 · /확인 때 다시 확인한다.
"""

import json


def refresh_solved(client, profile: dict, items: list[dict], now_iso: str) -> int:
    handle = profile.get("solvedHandle") or profile.get("bojHandle")
    if not handle:
        return 0
    newly = 0
    for it in items:
        if it.get("type") != "algorithm" or it.get("verifier") != "solvedac" or it.get("status") == "done":
            continue
        if client.has_solved(handle, int(it["id"])):
            it.update(status="done", doneAt=now_iso)
            newly += 1
    return newly


def sync_solved(repo, client, profile: dict, day, now_iso: str) -> int:
    """오늘 미션의 solved.ac 항목을 확인해 저장. 새로 완료된 개수"""
    from core.solvedac import SolvedAcError
    import copy
    from core.mission import save_item_changes
    mission = repo.get_mission(profile["userId"], day)
    if not mission or client is None:
        return 0
    before = copy.deepcopy(mission["items"])
    try:
        newly = refresh_solved(client, profile, mission["items"], now_iso)
    except SolvedAcError as e:
        print(json.dumps({"level": "warn", "user": profile["userId"], "solvedac_check": e.code}))
        return 0
    if newly:
        save_item_changes(repo, profile["userId"], day, before, mission["items"])
    return newly
