"""DataRepo 抽象基类"""
from abc import ABC, abstractmethod

import pandas as pd


class DataRepo(ABC):
    """数据仓库抽象接口"""

    @abstractmethod
    def get_history(
        self, code: str, start: str, end: str, adj: bool = True
    ) -> pd.DataFrame:
        """获取单只股票历史行情

        Args:
            code: 股票代码 (e.g. "000001.SZ")
            start: 起始日期 "YYYY-MM-DD"
            end: 结束日期 "YYYY-MM-DD"
            adj: 是否前复权

        Returns:
            DataFrame，index=date，columns=[open,high,low,close,volume,amount,pct_change,turnover]
        """
        ...

    @abstractmethod
    def get_market_history(
        self, codes: list[str] | None, start: str, end: str, adj: bool = True
    ) -> pd.DataFrame:
        """批量获取多只股票历史行情

        Args:
            codes: 股票代码列表，None 表示全部
            start: 起始日期
            end: 结束日期
            adj: 是否前复权

        Returns:
            DataFrame，columns=[date,code,open,high,low,close,volume,amount,pct_change,turnover]
        """
        ...

    @abstractmethod
    def get_index_history(
        self, code: str, start: str, end: str
    ) -> pd.DataFrame:
        """获取指数历史行情

        Args:
            code: 指数代码 (e.g. "000300.SH")
            start: 起始日期
            end: 结束日期

        Returns:
            DataFrame，index=date
        """
        ...
