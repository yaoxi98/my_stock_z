"""交易过滤器: 涨跌停限制 + 停牌检测"""
import logging

logger = logging.getLogger(__name__)

PRICE_LIMIT = {
    "main": 0.10, "sme": 0.10, "chinext": 0.20, "star": 0.20, "bj": 0.30,
}

BOARD_PREFIXES = {
    "main": ["600", "601", "603", "605", "000", "001"],
    "sme": ["002", "003"],
    "chinext": ["300", "301"],
    "star": ["688", "689"],
    "bj": ["43", "83", "87", "92"],
}

def classify_board(code: str) -> str:
    pure = code.split(".")[0] if "." in code else code
    if pure.startswith("688") or pure.startswith("689"):
        return "star"
    elif pure[:2] == "60":
        return "main"
    elif pure.startswith("002") or pure.startswith("003"):
        return "sme"
    elif pure.startswith("000") or pure.startswith("001"):
        return "main"
    elif pure.startswith("30"):
        return "chinext"
    elif pure[:2] in ("43", "83", "87", "92"):
        return "bj"
    return "main"

def get_price_limit_pct(code: str) -> float:
    board = classify_board(code)
    return PRICE_LIMIT.get(board, 0.10)

def is_limit_up(code: str, pct_change: float) -> bool:
    limit = get_price_limit_pct(code) * 100
    threshold = limit - 0.5
    return pct_change >= threshold

def is_limit_down(code: str, pct_change: float) -> bool:
    limit = get_price_limit_pct(code) * 100
    threshold = -(limit - 0.5)
    return pct_change <= threshold

def is_suspended(volume: float) -> bool:
    return volume is None or volume <= 0

def can_buy(code: str, pct_change: float, volume: float) -> bool:
    if is_suspended(volume):
        return False
    if is_limit_up(code, pct_change):
        return False
    return True

def can_sell(code: str, pct_change: float, volume: float) -> bool:
    if is_suspended(volume):
        return False
    if is_limit_down(code, pct_change):
        return False
    return True
