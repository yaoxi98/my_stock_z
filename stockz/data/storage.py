"""数据写入层 — 将获取的数据存入 SQLite"""
import sqlite3
from typing import Optional

import pandas as pd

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
        """保存日线行情（upsert）

        Args:
            df: 包含 HISTORY_COLS 列的 DataFrame

        Returns:
            写入行数
        """
        if df.empty:
            return 0
        conn = self._get_conn()
        try:
            count = df.to_sql(
                "stock_history", conn, if_exists="append", index=False,
                method="multi",
            )
        except sqlite3.IntegrityError:
            # Fallback: INSERT OR REPLACE row by row
            count = 0
            for _, row in df.iterrows():
                conn.execute(
                    "INSERT OR REPLACE INTO stock_history VALUES (?,?,?,?,?,?,?,?,?,?)",
                    tuple(row[["date", "code", "open", "high", "low", "close",
                               "volume", "amount", "pct_change", "turnover"]]),
                )
                count += 1
            conn.commit()
        finally:
            conn.close()
        logger.info("写入 stock_history %d 行", count or len(df))
        return count or len(df)

    def save_adj_factor(self, df: pd.DataFrame) -> int:
        """保存复权因子"""
        if df.empty:
            return 0
        conn = self._get_conn()
        try:
            for _, row in df.iterrows():
                conn.execute(
                    "INSERT OR REPLACE INTO adj_factor VALUES (?,?,?)",
                    (row["date"], row["code"], row["adj_factor"]),
                )
            conn.commit()
        finally:
            conn.close()
        logger.info("写入 adj_factor %d 行", len(df))
        return len(df)

    def save_index_daily(self, df: pd.DataFrame) -> int:
        """保存指数日线"""
        if df.empty:
            return 0
        conn = self._get_conn()
        try:
            for _, row in df.iterrows():
                conn.execute(
                    "INSERT OR REPLACE INTO index_history VALUES (?,?,?,?)",
                    (row["date"], row["code"], row["close"], row["volume"]),
                )
            conn.commit()
        finally:
            conn.close()
        logger.info("写入 index_history %d 行", len(df))
        return len(df)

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