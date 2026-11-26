"""技术指标因子"""
import numpy as np
import pandas as pd

from stockz.factor.base import BaseFactor
from stockz.factor.registry import FactorRegistry


@FactorRegistry.register
class RSI14(BaseFactor):
    name = "rsi_14"
    description = "14日RSI"
    category = "technical"
    lookback = 14

    def compute(self, df: pd.DataFrame) -> pd.Series:
        delta = df["close"].diff()
        gain = delta.where(delta > 0, 0).rolling(14, min_periods=7).mean()
        loss = (-delta.where(delta < 0, 0)).rolling(14, min_periods=7).mean()
        rs = gain / loss.replace(0, np.nan)
        return 100 - (100 / (1 + rs))


@FactorRegistry.register
class Volatility20D(BaseFactor):
    name = "volatility_20d"
    description = "20日已实现波动率"
    category = "technical"
    lookback = 20

    def compute(self, df: pd.DataFrame) -> pd.Series:
        return df["close"].pct_change().rolling(20, min_periods=10).std()


@FactorRegistry.register
class ATRPercent(BaseFactor):
    name = "atr_pct"
    description = "ATR/close（归一化平均真实波幅）"
    category = "technical"
    lookback = 14

    def compute(self, df: pd.DataFrame) -> pd.Series:
        prev_close = df["close"].shift(1)
        tr = pd.concat([
            df["high"] - df["low"],
            (df["high"] - prev_close).abs(),
            (df["low"] - prev_close).abs(),
        ], axis=1).max(axis=1)
        atr = tr.rolling(14, min_periods=7).mean()
        return atr / df["close"].replace(0, np.nan)
