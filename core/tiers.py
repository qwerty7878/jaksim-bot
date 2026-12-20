"""solved.ac 난이도(level) <-> 티어 문자열 변환.

level 1~30 = 브론즈5 ~ 루비1. 0은 Unrated.
예) 6 = s5(실버5), 8 = s3, 13 = g3
"""

_GROUPS = "bsgpdr"
_NAMES = {"b": "브론즈", "s": "실버", "g": "골드", "p": "플래티넘", "d": "다이아", "r": "루비"}

MIN_LEVEL = 1
MAX_LEVEL = 30
DEFAULT_LEVEL = 6  # 티어 정보가 없을 때 실버5부터


def clamp(level: int) -> int:
    # DynamoDB에서 읽은 숫자는 Decimal이라 int로 바꿔 둔다
    return max(MIN_LEVEL, min(MAX_LEVEL, int(level)))


def level_to_str(level: int) -> str:
    """6 -> 's5'"""
    level = clamp(level)
    group = (level - 1) // 5
    rank = 5 - (level - 1) % 5
    return f"{_GROUPS[group]}{rank}"


def str_to_level(tier: str) -> int:
    """'s3' -> 8. 잘못된 입력이면 ValueError"""
    tier = tier.strip().lower()
    if len(tier) != 2 or tier[0] not in _GROUPS or tier[1] not in "12345":
        raise ValueError(f"티어 형식이 아니에요: {tier} (예: s3, g5)")
    return _GROUPS.index(tier[0]) * 5 + (6 - int(tier[1]))


def level_to_korean(level: int) -> str:
    """8 -> '실버3'"""
    s = level_to_str(level)
    return f"{_NAMES[s[0]]}{s[1]}"
