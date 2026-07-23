"""数据层便捷接口"""
from typing import Optional

import pandas as pd

from stockz.data.sqlite_repo import SQLiteDataRepo
from stockz.utils.config import get_db_path

_default_repo: Optional[SQLiteDataRepo] = None


def get_repo(db_path: str | None = None) -> SQLiteDataRepo:
    """获取默认 DataRepo 实例（单例）"""
    global _default_repo
    if _default_repo is None or db_path is not None:
        path = db_path or get_db_path()
        _default_repo = SQLiteDataRepo(path)
    return _default_repo


def get_history(
    code: str, start: str, end: str, adj: bool = True, db_path: str | None = None
) -> pd.DataFrame:
    """便捷接口：获取单只股票历史行情"""
    return get_repo(db_path).get_history(code, start, end, adj=adj)


def get_market_history(
    codes: list[str] | None,
    start: str,
    end: str,
    adj: bool = True,
    db_path: str | None = None,
) -> pd.DataFrame:
    """便捷接口：批量获取多只股票历史行情"""
    return get_repo(db_path).get_market_history(codes, start, end, adj=adj)


def get_index_history(
    code: str, start: str, end: str, db_path: str | None = None
) -> pd.DataFrame:
    """便捷接口：获取指数历史行情"""
    return get_repo(db_path).get_index_history(code, start, end)
