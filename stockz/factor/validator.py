"""因子有效性验证"""
from dataclasses import dataclass
from typing import Optional
import numpy as np
import pandas as pd
from stockz.factor.base import BaseFactor
from stockz.data.repo import DataRepo


@dataclass
class FactorReport:
    """因子验证报告"""
    ic_mean: float
    icir: float
    ic_positive_ratio: float
    quantile_returns: pd.DataFrame
    report_path: Optional[str] = None


class FactorValidator:
    """因子有效性验证器"""

    def __init__(self, factor: BaseFactor, data_repo: DataRepo):
        self.factor = factor
        self.repo = data_repo

    def run(self, start: str, end: str, horizon: int = 5, n_quantiles: int = 5) -> FactorReport:
        """完整验证流程"""
        ic_series = self.ic_series(start, end, horizon)
        ic_mean = float(ic_series.mean()) if not ic_series.empty else 0.0
        ic_std = float(ic_series.std()) if not ic_series.empty else 1.0
        icir = ic_mean / (ic_std + 1e-12)
        ic_pos = float((ic_series > 0).mean()) if not ic_series.empty else 0.0
        qr = self.quantile_returns(start, end, horizon, n_quantiles)

        return FactorReport(
            ic_mean=ic_mean,
            icir=icir,
            ic_positive_ratio=ic_pos,
            quantile_returns=qr,
        )

    def ic_series(self, start: str, end: str, horizon: int = 5) -> pd.Series:
        """逐日截面 Rank IC"""
        market_df = self.repo.get_market_history(None, start, end, adj=True)
        if market_df.empty:
            return pd.Series(dtype=float)

        if "date" not in market_df.columns:
            market_df = market_df.reset_index()
        market_df["date"] = pd.to_datetime(market_df["date"])

        # Compute factor
        factor_df = self.factor.compute_market(market_df)

        # Compute forward returns
        market_df = market_df.sort_values(["code", "date"])
        market_df["fwd_return"] = market_df.groupby("code")["close"].transform(
            lambda s: s.shift(-horizon) / s - 1
        )

        # Merge
        merged = market_df[["date", "code", "fwd_return"]].merge(
            factor_df, on=["date", "code"], how="inner"
        )
        merged = merged.dropna(subset=[self.factor.name, "fwd_return"])

        if merged.empty:
            return pd.Series(dtype=float)

        # Rank IC per day
        def rank_ic(group):
            if len(group) < 5:
                return np.nan
            return group[self.factor.name].rank().corr(group["fwd_return"].rank())

        ic = merged.groupby("date").apply(rank_ic)
        return ic.dropna()

    def quantile_returns(self, start: str, end: str, horizon: int = 5, n_quantiles: int = 5) -> pd.DataFrame:
        """N分组累计收益"""
        market_df = self.repo.get_market_history(None, start, end, adj=True)
        if market_df.empty:
            return pd.DataFrame()

        if "date" not in market_df.columns:
            market_df = market_df.reset_index()
        market_df["date"] = pd.to_datetime(market_df["date"])

        factor_df = self.factor.compute_market(market_df)
        market_df = market_df.sort_values(["code", "date"])
        market_df["fwd_return"] = market_df.groupby("code")["close"].transform(
            lambda s: s.shift(-horizon) / s - 1
        )

        merged = market_df[["date", "code", "fwd_return"]].merge(
            factor_df, on=["date", "code"], how="inner"
        )
        merged = merged.dropna(subset=[self.factor.name, "fwd_return"])

        if merged.empty:
            return pd.DataFrame()

        # Assign quantile per day
        def assign_quantile(group):
            try:
                group["quantile"] = pd.qcut(group[self.factor.name], n_quantiles, labels=False, duplicates="drop")
            except ValueError:
                group["quantile"] = 0
            return group

        merged = merged.groupby("date", group_keys=False).apply(assign_quantile)

        # Mean return per quantile
        result = merged.groupby("quantile")["fwd_return"].mean().reset_index()
        result.columns = ["quantile", "mean_return"]
        return result
