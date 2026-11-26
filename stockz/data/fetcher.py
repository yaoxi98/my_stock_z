"""Tushare 数据获取器"""
import time

import pandas as pd

from stockz.data.calendar import format_stock_code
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
        # 直接把 token 传给 pro_api，不用 ts.set_token：
        # set_token 会往 ~/tk.csv 写文件，在只读/受限环境（容器、沙箱）里会直接抛 PermissionError
        self._pro = ts.pro_api(token)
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

        return self._normalize_daily(df)

    @staticmethod
    def _normalize_daily(df: pd.DataFrame) -> pd.DataFrame:
        """tushare 日线列名/日期格式标准化，补齐 HISTORY_COLS"""
        df = df.rename(columns={
            "ts_code": "code",
            "trade_date": "date",
            "vol": "volume",
            "pct_chg": "pct_change",
            "turnover_rate": "turnover",
        })
        df["date"] = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")
        for col in HISTORY_COLS:
            if col not in df.columns:
                df[col] = None
        return df[HISTORY_COLS].sort_values(["date", "code"]).reset_index(drop=True)

    def fetch_daily_by_date(self, trade_date: str) -> pd.DataFrame:
        """按交易日获取全市场日线（增量更新用，1 次调用覆盖全市场）

        Args:
            trade_date: 交易日 YYYYMMDD 或 YYYY-MM-DD

        Returns:
            DataFrame with columns matching HISTORY_COLS
        """
        date_fmt = trade_date.replace("-", "")
        self._throttle()
        df = self._pro.daily(trade_date=date_fmt)
        if df is None or df.empty:
            logger.warning("无日线数据: 交易日 %s", trade_date)
            return pd.DataFrame(columns=HISTORY_COLS)
        return self._normalize_daily(df)

    def fetch_adj_factor_by_date(self, trade_date: str) -> pd.DataFrame:
        """按交易日获取全市场复权因子"""
        date_fmt = trade_date.replace("-", "")
        self._throttle()
        df = self._pro.adj_factor(trade_date=date_fmt)
        if df is None or df.empty:
            return pd.DataFrame(columns=["date", "code", "adj_factor"])
        df = df.rename(columns={"ts_code": "code", "trade_date": "date"})
        df["date"] = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")
        return df[["date", "code", "adj_factor"]].sort_values("code").reset_index(drop=True)

    def fetch_index_daily_by_date(self, code: str, trade_date: str) -> pd.DataFrame:
        """按交易日获取指数日线"""
        date_fmt = trade_date.replace("-", "")
        self._throttle()
        df = self._pro.index_daily(ts_code=code, trade_date=date_fmt)
        if df is None or df.empty:
            return pd.DataFrame(columns=["date", "code", "close", "volume"])
        df = df.rename(columns={"ts_code": "code", "trade_date": "date", "vol": "volume"})
        df["date"] = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")
        return df[["date", "code", "close", "volume"]]

    def fetch_trade_cal(self, start: str, end: str, exchange: str = "SSE") -> list[str]:
        """获取区间内的交易日列表（YYYY-MM-DD）"""
        self._throttle()
        df = self._pro.trade_cal(
            exchange=exchange,
            start_date=start.replace("-", ""),
            end_date=end.replace("-", ""),
            is_open="1",
        )
        if df is None or df.empty:
            return []
        return sorted(pd.to_datetime(df["cal_date"]).dt.strftime("%Y-%m-%d").tolist())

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

    def fetch_daily_basic(self, trade_date: str) -> pd.DataFrame:
        """按交易日获取全市场每日指标（当前只需要换手率）

        Args:
            trade_date: 交易日YYYYMMDD 或 YYYY-MM-DD

        Returns:
            DataFrame[date, code, turnover]
        """
        date_fmt = trade_date.replace("-", "")
        self._throttle()
        df = self._pro.daily_basic(
            trade_date=date_fmt,
            fields="ts_code,trade_date,turnover_rate",
        )
        if df is None or df.empty:
            return pd.DataFrame(columns=["date", "code", "turnover"])

        df = df.rename(columns={
            "ts_code": "code",
            "trade_date": "date",
            "turnover_rate": "turnover",
        })
        df["date"] = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")
        return df[["date", "code", "turnover"]]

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
