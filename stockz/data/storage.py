"""数据写入层 — 将获取的数据存入 SQLite"""
import sqlite3
from typing import Optional

import pandas as pd

from stockz.data.types import HISTORY_COLS
from stockz.utils.config import get_db_path
from stockz.utils.logger import get_logger

logger = get_logger(__name__)


class Storage:
    """数据写入 SQLite 的封装"""

    def __init__(self, db_path: str | None = None):
        self._db_path = db_path or get_db_path()
        self._ensure_tables()

    def _get_conn(self) -> sqlite3.Connection:
        return sqlite3.connect(self._db_path)

    def _ensure_tables(self):
        """确保表结构存在"""
        conn = self._get_conn()
        try:
            conn.execute("""CREATE TABLE IF NOT EXISTS stock_history (
                date TEXT NOT NULL,
                code TEXT NOT NULL,
                open REAL, high REAL, low REAL, close REAL,
                volume REAL, amount REAL, pct_change REAL, turnover REAL,
                PRIMARY KEY (code, date)
            )""")
            conn.execute("""CREATE TABLE IF NOT EXISTS adj_factor (
                date TEXT NOT NULL,
                code TEXT NOT NULL,
                adj_factor REAL NOT NULL,
                PRIMARY KEY (code, date)
            )""")
            conn.execute("""CREATE TABLE IF NOT EXISTS index_history (
                date TEXT NOT NULL,
                code TEXT NOT NULL,
                close REAL, volume REAL,
                PRIMARY KEY (code, date)
            )""")
            conn.commit()
        finally:
            conn.close()

    def save_daily(self, df: pd.DataFrame) -> int:
        """保存日线行情（幂等 upsert，同一 (code, date) 会被覆盖）

        Args:
            df: 包含 HISTORY_COLS 列的 DataFrame

        Returns:
            写入行数
        """
        if df.empty:
            return 0
        sub = df[HISTORY_COLS].copy()
        sub["date"] = sub["date"].astype(str)
        sub["code"] = sub["code"].astype(str)
        for col in HISTORY_COLS[2:]:
            sub[col] = pd.to_numeric(sub[col], errors="coerce").astype(float)

        conn = self._get_conn()
        try:
            conn.executemany(
                "INSERT OR REPLACE INTO stock_history "
                "(date, code, open, high, low, close, volume, amount, pct_change, turnover) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                sub.itertuples(index=False, name=None),
            )
            conn.commit()
        finally:
            conn.close()
        logger.info("写入 stock_history %d 行", len(sub))
        return len(sub)

    def save_adj_factor(self, df: pd.DataFrame) -> int:
        """保存复权因子（幂等 upsert）"""
        if df.empty:
            return 0
        sub = df[["date", "code", "adj_factor"]].copy()
        sub["date"] = sub["date"].astype(str)
        sub["code"] = sub["code"].astype(str)
        sub["adj_factor"] = pd.to_numeric(sub["adj_factor"], errors="coerce").astype(float)
        conn = self._get_conn()
        try:
            conn.executemany(
                "INSERT OR REPLACE INTO adj_factor (date, code, adj_factor) VALUES (?,?,?)",
                sub.itertuples(index=False, name=None),
            )
            conn.commit()
        finally:
            conn.close()
        logger.info("写入 adj_factor %d 行", len(sub))
        return len(sub)

    def save_index_daily(self, df: pd.DataFrame) -> int:
        """保存指数日线（幂等 upsert）"""
        if df.empty:
            return 0
        sub = df[["date", "code", "close", "volume"]].copy()
        sub["date"] = sub["date"].astype(str)
        sub["code"] = sub["code"].astype(str)
        for col in ("close", "volume"):
            sub[col] = pd.to_numeric(sub[col], errors="coerce").astype(float)
        conn = self._get_conn()
        try:
            conn.executemany(
                "INSERT OR REPLACE INTO index_history (date, code, close, volume) VALUES (?,?,?,?)",
                sub.itertuples(index=False, name=None),
            )
            conn.commit()
        finally:
            conn.close()
        logger.info("写入 index_history %d 行", len(sub))
        return len(sub)

    def update_turnover(self, df: pd.DataFrame) -> int:
        """把换手率回填到已存在的 stock_history 行

        Args:
            df: 包含 date / code / turnover 三列的 DataFrame

        Returns:
            实际更新的行数
        """
        if df.empty:
            return 0
        sub = df[["date", "code", "turnover"]].dropna(subset=["turnover"])
        if sub.empty:
            return 0
        conn = self._get_conn()
        try:
            before = conn.total_changes
            # 按主键 (code, date) 逐行更新，避免整表/整日分区扫描
            conn.executemany(
                "UPDATE stock_history SET turnover=? WHERE code=? AND date=?",
                ((float(t), c, d) for d, c, t in sub.itertuples(index=False, name=None)),
            )
            conn.commit()
            return conn.total_changes - before
        finally:
            conn.close()

    def list_codes(self) -> list[str]:
        """列出数据库中所有已有股票代码"""
        conn = self._get_conn()
        try:
            rows = conn.execute("SELECT DISTINCT code FROM stock_history ORDER BY code").fetchall()
            return [r[0] for r in rows]
        finally:
            conn.close()

    def get_latest_date(self, code: str) -> Optional[str]:
        """获取某只股票在数据库中的最新日期"""
        conn = self._get_conn()
        try:
            row = conn.execute(
                "SELECT MAX(date) FROM stock_history WHERE code=?", (code,)
            ).fetchone()
            return row[0] if row and row[0] else None
        finally:
            conn.close()