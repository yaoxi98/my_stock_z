"""交易日历与股票代码工具"""
import json
import logging
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

from stockz.utils.config import get_project_root
from stockz.utils.logger import get_logger

logger = get_logger(__name__)

# ---------------------------------------------------------------------------
# 股票代码格式化
# ---------------------------------------------------------------------------


def format_stock_code(code: str) -> str:
    """格式化股票代码，自动补齐6位并追加市场后缀

    规则: 6xx/5xx -> .SH, 0xx/3xx/1xx -> .SZ, 4xx/8xx/920xxx -> .BJ
    """
    code = code.strip()
    if "." in code:
        pure, suffix = code.split(".", 1)
        suffix = suffix.upper()
        if suffix in ("SZ", "SH", "BJ"):
            return f"{pure.zfill(6)}.{suffix}"
    code = code.zfill(6)
    if code.startswith(("6", "5")):
        return f"{code}.SH"
    elif code.startswith(("4", "8")) or code.startswith("92"):
        return f"{code}.BJ"
    else:
        return f"{code}.SZ"


def get_pure_code(code: str) -> str:
    """提取纯数字代码（去掉市场后缀）"""
    return code.strip().split(".")[0].zfill(6)


def get_market(code: str) -> str:
    """获取市场标识 (SH/SZ/BJ)"""
    code = code.strip()
    if "." in code:
        suffix = code.split(".", 1)[1].upper()
        if suffix in ("SZ", "SH", "BJ"):
            return suffix
    pure = get_pure_code(code)
    if pure.startswith(("6", "5")):
        return "SH"
    elif pure.startswith(("4", "8")) or pure.startswith("92"):
        return "BJ"
    return "SZ"


# ---------------------------------------------------------------------------
# 交易日历
# ---------------------------------------------------------------------------

_HOLIDAYS: set[str] = set()


def _load_holidays() -> set[str]:
    """从 config/holidays.json 加载节假日集合"""
    global _HOLIDAYS
    if _HOLIDAYS:
        return _HOLIDAYS
    holidays_path = get_project_root() / "config" / "holidays.json"
    if not holidays_path.exists():
        logger.warning("holidays.json 不存在: %s", holidays_path)
        return _HOLIDAYS
    with open(holidays_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    for key, dates in data.items():
        if key.startswith("_"):
            continue
        if isinstance(dates, list):
            _HOLIDAYS.update(dates)
    return _HOLIDAYS


def is_trading_day(date: Optional[datetime] = None) -> bool:
    """判断是否为交易日"""
    if date is None:
        date = datetime.now()
    if date.weekday() >= 5:
        return False
    holidays = _load_holidays()
    if date.strftime("%Y-%m-%d") in holidays:
        return False
    return True


def get_latest_trading_day(date: Optional[datetime] = None) -> str:
    """获取最近的交易日（含当天）"""
    if date is None:
        date = datetime.now()
    while not is_trading_day(date):
        date -= timedelta(days=1)
    return date.strftime("%Y-%m-%d")


def trading_days_between(start: str, end: str) -> list[str]:
    """获取起止日期间所有交易日列表"""
    s = datetime.strptime(start, "%Y-%m-%d")
    e = datetime.strptime(end, "%Y-%m-%d")
    dates = []
    while s <= e:
        if is_trading_day(s):
            dates.append(s.strftime("%Y-%m-%d"))
        s += timedelta(days=1)
    return dates
