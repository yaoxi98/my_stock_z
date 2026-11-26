"""因子注册表"""
from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar

from stockz.factor.base import BaseFactor

if TYPE_CHECKING:
    import pandas as pd


class FactorRegistry:
    """全局因子注册表"""
    _factors: ClassVar[dict[str, BaseFactor]] = {}

    @classmethod
    def register(cls, factor_or_cls):
        """装饰器或直接调用注册"""
        if isinstance(factor_or_cls, type):
            instance = factor_or_cls()
            cls._factors[instance.name] = instance
            return factor_or_cls
        else:
            cls._factors[factor_or_cls.name] = factor_or_cls
            return factor_or_cls

    @classmethod
    def get(cls, name: str) -> BaseFactor:
        if name not in cls._factors:
            raise KeyError(f"因子 '{name}' 未注册。已注册: {list(cls._factors.keys())}")
        return cls._factors[name]

    @classmethod
    def list(cls, category: str | None = None) -> list[str]:
        if category:
            return [name for name, f in cls._factors.items() if f.category == category]
        return list(cls._factors.keys())

    @classmethod
    def compute_batch(cls, names: list[str], market_df) -> pd.DataFrame:
        """批量计算多个因子，返回宽表"""
        result = market_df[["date", "code"]].copy()
        for name in names:
            factor = cls.get(name)
            factor_df = factor.compute_market(market_df)
            result = result.merge(factor_df[["date", "code", name]], on=["date", "code"], how="left")
        return result
