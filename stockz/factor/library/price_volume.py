"""量价因子"""
import numpy as np
import pandas as pd

from stockz.factor.base import BaseFactor
from stockz.factor.registry import FactorRegistry


@FactorRegistry.register
class Momentum5D(BaseFactor):
    name = "momentum_5d"
    description = "5日动量（收益率）"
    category = "price_volume"
    lookback = 5

    def compute(self, df: pd.DataFrame) -> pd.Series:
        return df["close"].pct_change(5)


@FactorRegistry.register
class Momentum20D(BaseFactor):
    name = "momentum_20d"
    description = "20日动量"
    category = "price_volume"
    lookback = 20

    def compute(self, df: pd.DataFrame) -> pd.Series:
        return df["close"].pct_change(20)


@FactorRegistry.register
class VolSurprise(BaseFactor):
    name = "vol_surprise"
    description = "量能异动（5日均量/20日均量）"
    category = "price_volume"
    lookback = 25

    def compute(self, df: pd.DataFrame) -> pd.Series:
        vol5 = df["volume"].rolling(5, min_periods=3).mean()
        vol20 = df["volume"].rolling(20, min_periods=10).mean()
        return vol5 / vol20.replace(0, np.nan)


@FactorRegistry.register
class TurnoverMean5D(BaseFactor):
    name = "turnover_mean_5d"
    description = "5日平均换手率"
    category = "price_volume"
    lookback = 5

    def compute(self, df: pd.DataFrame) -> pd.Series:
        if "turnover" in df.columns:
            return df["turnover"].rolling(5, min_periods=3).mean()
        return pd.Series(np.nan, index=df.index)


@FactorRegistry.register
class PricePosition20(BaseFactor):
    name = "price_position_20"
    description = "20日价格位置 (close - low_20) / (high_20 - low_20)"
    category = "price_volume"
    lookback = 20

    def compute(self, df: pd.DataFrame) -> pd.Series:
        high20 = df["high"].rolling(20, min_periods=10).max()
        low20 = df["low"].rolling(20, min_periods=10).min()
        spread = (high20 - low20).replace(0, np.nan)
        return (df["close"] - low20) / spread
