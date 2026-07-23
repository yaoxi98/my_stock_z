"""Tushare 数据获取器"""
import time
from typing import Optional

import pandas as pd

from stockz.data.calendar import format_stock_code, get_latest_trading_day
from stockz.data.types import HISTORY_COLS
from stockz.utils.config import load_config
from stockz.utils.logger import get_logger

logger = get_logger(__name__)


class TushareFetcher:
    """通过 Tushare API 获取 A 股数据"""

    def __init__(self, token: str | None = None):
        import tushare as ts

        if token is None:
            settings = load_config("settings")
            token = settings.get("tushare", {}).get("token", "")
        ts.set_token(token)
        self._pro = ts.pro_api()
        self._call_interval = 0.3  # 限频

    def _throttle(self):
        time.sleep(self._call_interval)

    def fetch_daily(
        self, code: str, start: str, end: str
    ) -> pd.DataFrame:
        """获取日线行情

        Args:
            code: 股票代码 (e.g. "000001.SZ")
            start: 起始日期 YYYYMMDD 或 YYYY-MM-DD
            end: 结束日期

        Returns:
            DataFrame with columns matching HISTORY_COLS
        """
        code = format_stock_code(code)
        start_fmt = start.replace("-", "")
        end_fmt = end.replace("-", "")

        self._throttle()
        df = self._pro.daily(
            ts_code=code, start_date=start_fmt, end_date=end_fmt
        )
        if df is None or df.empty:
            logger.warning("无日线数据: %s [%s, %s]", code, start, end)
            return pd.DataFrame(columns=HISTORY_COLS)

        # 标准化列名
        df = df.rename(columns={
            "ts_code": "code",
            "trade_date": "date",
            "vol": "volume",
            "pct_chg": "pct_change",
            "turnover_rate": "turnover",
        })

        # 日期格式 YYYYMMDD -> YYYY-MM-DD
        df["date"] = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")

        # 补齐可能缺失的列
        for col in HISTORY_COLS:
            if col not in df.columns:
                df[col] = None

        return df[HISTORY_COLS].sort_values("date").reset_index(drop=True)

    def fetch_adj_factor(
        self, code: str, start: str, end: str
    ) -> pd.DataFrame:
        """获取复权因子"""
        code = format_stock_code(code)
        start_fmt = start.replace("-", "")
        end_fmt = end.replace("-", "")

        self._throttle()
        df = self._pro.adj_factor(
            ts_code=code, start_date=start_fmt, end_date=end_fmt
        )
        if df is None or df.empty:
            return pd.DataFrame(columns=["date", "code", "adj_factor"])

        df = df.rename(columns={"ts_code": "code", "trade_date": "date"})
        df["date"] = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")
        return df[["date", "code", "adj_factor"]].sort_values("date").reset_index(drop=True)

    def fetch_index_daily(
        self, code: str, start: str, end: str
    ) -> pd.DataFrame:
        """获取指数日线"""
        start_fmt = start.replace("-", "")
        end_fmt = end.replace("-", "")

        self._throttle()
        df = self._pro.index_daily(
            ts_code=code, start_date=start_fmt, end_date=end_fmt
        )
        if df is None or df.empty:
            return pd.DataFrame(columns=["date", "code", "close", "volume"])

        df = df.rename(columns={
            "ts_code": "code",
            "trade_date": "date",
            "vol": "volume",
        })
        df["date"] = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")
        return df[["date", "code", "close", "volume"]].sort_values("date").reset_index(drop=True)

    def fetch_stock_list(self) -> pd.DataFrame:
        """获取全部上市股票列表"""
        self._throttle()
        df = self._pro.stock_basic(
            exchange="", list_status="L",
            fields="ts_code,symbol,name,area,industry,list_date"
        )
        if df is None or df.empty:
            return pd.DataFrame()
        df = df.rename(columns={"ts_code": "code"})
        return df
