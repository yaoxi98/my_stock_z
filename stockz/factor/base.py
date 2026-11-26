"""因子基类"""
from abc import ABC, abstractmethod

import pandas as pd


class BaseFactor(ABC):
    """因子抽象基类"""
    name: str = ""
    description: str = ""
    category: str = ""  # price_volume / technical / fundamental
    lookback: int = 0   # 需要的历史回看天数

    @abstractmethod
    def compute(self, df: pd.DataFrame) -> pd.Series:
        """
        输入：单只股票 OHLCV DataFrame（日期升序）
             列：date, open, high, low, close, volume, amount, pct_change, turnover
        输出：与 df 等长的 Series，index 对齐
        """

    def compute_market(self, market_df: pd.DataFrame) -> pd.DataFrame:
        """
        批量截面计算（默认按 code 分组调用 compute）
        输入：含 code 列的 DataFrame
        输出：DataFrame(date, code, factor_value)
        """
        results = []
        for code, group in market_df.groupby("code"):
            g = group.sort_values("date").reset_index(drop=True)
            vals = self.compute(g)
            out = pd.DataFrame({"date": g["date"], "code": code, self.name: vals.values})
            results.append(out)
        if not results:
            return pd.DataFrame(columns=["date", "code", self.name])
        return pd.concat(results, ignore_index=True)
