"""활동 점수와 작심 Lv. 봇이 확인한 활동만 점수가 된다."""

POINTS = {"mission_success": 10, "verify": 5, "apply": 5}
THRESHOLDS = [0, 30, 100, 250, 500, 1000, 2000, 4000]  # Lv1부터


def level_of(points: int) -> tuple[int, int | None]:
    """(레벨, 다음 레벨까지 필요한 누적 점수 또는 None)"""
    lv = sum(1 for t in THRESHOLDS if points >= t)
    nxt = THRESHOLDS[lv] if lv < len(THRESHOLDS) else None
    return lv, nxt


def level_text(points: int) -> str:
    lv, nxt = level_of(int(points or 0))
    return f"작심 Lv.{lv} · {int(points or 0)}점" + (f" (다음 레벨까지 {nxt - int(points or 0)}점)" if nxt else " (최고 레벨)")
