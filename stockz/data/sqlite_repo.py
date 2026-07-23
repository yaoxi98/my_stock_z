"""SQLite 数据仓库实现"""
import sqlite3

import numpy as np
import pandas as pd

from stockz.data.repo import DataRepo
from stockz.data.types import COL_CODE, COL_DATE, OHLC_COLS
from stockz.utils.logger import get_logger

logger = get_logger(__name__)


class SQLiteDataRepo(DataRepo):
    """基于 SQLite 的数据仓库"""

    def __init__(self, db_path: str):
        self._db_path = db_path

    def _get_conn(self) -> sqlite3.Connection:
        return sqlite3.connect(self._db_path)

    # ------------------------------------------------------------------
    # 单股历史
    # ------------------------------------------------------------------

    def get_history(
        self, code: str, start: str, end: str, adj: bool = True
    ) -> pd.DataFrame:
        """获取单只股票历史行情，adj=True 应用前复权"""
        conn = self._get_conn()
        try:
            df = pd.read_sql(
                "SELECT * FROM stock_history WHERE code=? AND date BETWEEN ? AND ? ORDER BY date",
                conn,
                params=(code, start, end),
            )
            if adj and not df.empty:
                adj_series = self._load_adj_factor_single(conn, code, start, end)
                if not adj_series.empty:
                    df = self._apply_qfq_single(df, adj_series, conn, code)
        finally:
            conn.close()

        if df.empty:
            return df

        df[COL_DATE] = pd.to_datetime(df[COL_DATE])
        df = df.set_index(COL_DATE)
        # Drop code column for single-stock result
        if COL_CODE in df.columns:
            df = df.drop(columns=[COL_CODE])
        return df

    def _load_adj_factor_single(
        self, conn: sqlite3.Connection, code: str, start: str, end: str
    ) -> pd.Series:
        """加载单只股票的复权因子 Series (index=date)"""
        df = pd.read_sql(
            "SELECT date, adj_factor FROM adj_factor WHERE code=? AND date BETWEEN ? AND ? ORDER BY date",
            conn,
            params=(code, start, end),
        )
        if df.empty:
            return pd.Series(dtype=float)
        df[COL_DATE] = pd.to_datetime(df[COL_DATE])
        return df.set_index(COL_DATE)["adj_factor"]

    def _get_latest_adj_factor(self, conn: sqlite3.Connection, code: str) -> float:
        """获取最新复权因子"""
        row = conn.execute(
            "SELECT adj_factor FROM adj_factor WHERE code=? ORDER BY date DESC LIMIT 1",
            (code,),
        ).fetchone()
        return row[0] if row else np.nan

    def _apply_qfq_single(
        self, df: pd.DataFrame, adj_series: pd.Series,
        conn: sqlite3.Connection, code: str
    ) -> pd.DataFrame:
        """对单股数据应用前复权: qfq_price = raw_price * (adj_factor / latest_adj)"""
        latest_adj = self._get_latest_adj_factor(conn, code)
        if np.isnan(latest_adj) or latest_adj <= 0:
            return df

        df = df.copy()
        df[COL_DATE] = pd.to_datetime(df[COL_DATE])
        df = df.merge(
            adj_series.rename("_adj").reset_index(),
            on=COL_DATE,
            how="left",
        )
        df["_adj"] = df["_adj"].ffill().bfill()
        valid = df["_adj"].notna()
        ratio = df["_adj"] / latest_adj
        for col in OHLC_COLS:
            if col in df.columns:
                df.loc[valid, col] = (df.loc[valid, col] * ratio[valid]).round(4)
        df = df.drop(columns=["_adj"], errors="ignore")
        # Restore date to string for downstream processing
        df[COL_DATE] = df[COL_DATE].dt.strftime("%Y-%m-%d")
        return df

    # ------------------------------------------------------------------
    # 批量历史
    # ------------------------------------------------------------------

    def get_market_history(
        self, codes: list[str] | None, start: str, end: str, adj: bool = True
    ) -> pd.DataFrame:
        """批量获取多只股票历史行情"""
        conn = self._get_conn()
        try:
            if codes is None:
                df = pd.read_sql(
                    "SELECT * FROM stock_history WHERE date BETWEEN ? AND ? ORDER BY date, code",
                    conn,
                    params=(start, end),
                )
            else:
                placeholders = ",".join("?" for _ in codes)
                df = pd.read_sql(
                    f"SELECT * FROM stock_history WHERE code IN ({placeholders}) "
                    f"AND date BETWEEN ? AND ? ORDER BY date, code",
                    conn,
                    params=codes + [start, end],
                )

            if adj and not df.empty:
                df = self._apply_qfq_batch(df, conn)
        finally:
            conn.close()

        if not df.empty:
            df[COL_DATE] = pd.to_datetime(df[COL_DATE])
        return df

    def _apply_qfq_batch(self, df: pd.DataFrame, conn: sqlite3.Connection) -> pd.DataFrame:
        """批量前复权：pivot+merge 向量化方式"""
        codes = df[COL_CODE].unique().tolist()
        placeholders = ",".join("?" for _ in codes)
        adj_df = pd.read_sql(
            f"SELECT date, code, adj_factor FROM adj_factor WHERE code IN ({placeholders})",
            conn,
            params=codes,
        )
        if adj_df.empty:
            return df

        # Latest adj_factor per code
        latest_adj = adj_df.sort_values("date").groupby("code")["adj_factor"].last()

        # Pivot + ffill
        adj_pivot = (
            adj_df.pivot(index="date", columns="code", values="adj_factor")
            .sort_index()
            .ffill()
        )
        adj_long = adj_pivot.stack(future_stack=True).reset_index()
        adj_long.columns = ["date", "code", "adj_factor"]

        # Merge adj_factor onto main df
        result = df.merge(adj_long, on=["date", "code"], how="left")
        result["adj_factor"] = result.groupby("code")["adj_factor"].transform(
            lambda s: s.ffill().bfill()
        )
        result = result.join(latest_adj.rename("latest_adj"), on="code")

        # Apply ratio to OHLC
        valid = (
            result["latest_adj"].notna()
            & (result["latest_adj"] > 0)
            & result["adj_factor"].notna()
        )
        ratio = result["adj_factor"] / result["latest_adj"]
        for col in OHLC_COLS:
            if col in result.columns:
                result.loc[valid, col] = (result.loc[valid, col] * ratio[valid]).round(4)

        return result.drop(columns=["adj_factor", "latest_adj"], errors="ignore")

    # ------------------------------------------------------------------
    # 指数历史
    # ------------------------------------------------------------------

    def get_index_history(self, code: str, start: str, end: str) -> pd.DataFrame:
        """获取指数历史行情"""
        conn = self._get_conn()
        try:
            df = pd.read_sql(
                "SELECT * FROM index_history WHERE code=? AND date BETWEEN ? AND ? ORDER BY date",
                conn,
                params=(code, start, end),
            )
        finally:
            conn.close()

        if df.empty:
            return df

        df[COL_DATE] = pd.to_datetime(df[COL_DATE])
        df = df.set_index(COL_DATE)
        if COL_CODE in df.columns:
            df = df.drop(columns=[COL_CODE])
        return df

    def get_stock_list(self) -> pd.DataFrame:
        """获取股票列表（从 stock_basic 表）"""
        conn = self._get_conn()
        try:
            df = pd.read_sql("SELECT * FROM stock_basic", conn)
        except Exception:
            df = pd.DataFrame()
        finally:
            conn.close()
        return df
