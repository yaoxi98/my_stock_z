"""stockz.data — 数据层

提供交易日历、数据仓库抽象、SQLite 实现及便捷接口。
"""
from stockz.data.calendar import (
    format_stock_code,
    get_latest_trading_day,
    get_market,
    get_pure_code,
    is_trading_day,
    trading_days_between,
)
from stockz.data.repo import DataRepo
from stockz.data.sqlite_repo import SQLiteDataRepo
from stockz.data.api import get_history, get_index_history, get_market_history, get_repo

# Alias for convenience — scripts use init_repo(db_path) as an explicit initializer
init_repo = get_repo
from stockz.data.types import (
    COL_CLOSE,
    COL_CODE,
    COL_DATE,
    COL_HIGH,
    COL_LOW,
    COL_OPEN,
    COL_VOLUME,
    HISTORY_COLS,
    OHLC_COLS,
)

__all__ = [
    # calendar
    "format_stock_code",
    "get_pure_code",
    "get_market",
    "is_trading_day",
    "get_latest_trading_day",
    "trading_days_between",
    # repo
    "DataRepo",
    "SQLiteDataRepo",
    # api
    "get_repo",
    "init_repo",
    "get_history",
    "get_market_history",
    "get_index_history",
    # types
    "COL_DATE",
    "COL_CODE",
    "COL_OPEN",
    "COL_HIGH",
    "COL_LOW",
    "COL_CLOSE",
    "COL_VOLUME",
    "OHLC_COLS",
    "HISTORY_COLS",
]
