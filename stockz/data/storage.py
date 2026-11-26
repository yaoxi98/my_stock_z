"""数据写入层 — 将获取的数据存入 SQLite"""
import sqlite3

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

    @staticmethod
    def _migrate_stock_basic(conn: sqlite3.Connection):
        """老库的 stock_basic 可能缺列（如 area），补齐以免写入失败"""
        existing = {row[1] for row in conn.execute("PRAGMA table_info(stock_basic)")}
        for col in ("name", "area", "industry", "list_date"):
            if col not in existing:
                conn.execute(f"ALTER TABLE stock_basic ADD COLUMN {col} TEXT")
                logger.info(f"stock_basic 补列: {col}")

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
            conn.execute("""CREATE TABLE IF NOT EXISTS stock_basic (
                code TEXT NOT NULL PRIMARY KEY,
                name TEXT,
                area TEXT,
                industry TEXT,
                list_date TEXT
            )""")
            self._migrate_stock_basic(conn)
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

    def save_stock_list(self, df: pd.DataFrame) -> int:
        """保存股票基础信息（code/name/industry...，幂等 upsert）

        stock_basic 是 ST 过滤、股票池统计的数据源；缺表会让 exclude_st 静默失效。
        """
        if df.empty:
            return 0
        cols = ["code", "name", "area", "industry", "list_date"]
        sub = df.copy()
        for c in cols:
            if c not in sub.columns:
                sub[c] = None
        sub = sub[cols]
        sub["code"] = sub["code"].astype(str)
        for c in ("name", "area", "industry", "list_date"):
            sub[c] = sub[c].astype(object)
        conn = self._get_conn()
        try:
            conn.executemany(
                "INSERT OR REPLACE INTO stock_basic (code, name, area, industry, list_date) "
                "VALUES (?,?,?,?,?)",
                sub.itertuples(index=False, name=None),
            )
            conn.commit()
        finally:
            conn.close()
        logger.info("写入 stock_basic %d 行", len(sub))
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

    def get_latest_date(self, code: str) -> str | None:
        """获取某只股票在数据库中的最新日期"""
        conn = self._get_conn()
        try:
            row = conn.execute(
                "SELECT MAX(date) FROM stock_history WHERE code=?", (code,)
            ).fetchone()
            return row[0] if row and row[0] else None
        finally:
            conn.close()