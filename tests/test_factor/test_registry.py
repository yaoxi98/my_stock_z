import pytest
import pandas as pd
import numpy as np
from stockz.factor import FactorRegistry, BaseFactor, FactorValidator, FactorReport


def _make_market_df(n_stocks=3, n_days=60):
    dfs = []
    for i, code in enumerate(["000001.SZ", "000002.SZ", "600519.SH"][:n_stocks]):
        dates = pd.date_range("2024-01-02", periods=n_days, freq="B")
        np.random.seed(42 + i)
        close = 10 * np.cumprod(1 + np.random.normal(0.001, 0.02, n_days))
        dfs.append(pd.DataFrame({
            "date": dates, "code": code,
            "open": close * 0.99, "high": close * 1.02,
            "low": close * 0.98, "close": close,
            "volume": np.random.randint(500000, 2000000, n_days).astype(float),
            "amount": close * 1000000,
            "pct_change": np.concatenate([[0], np.diff(close)/close[:-1]*100]),
            "turnover": np.random.uniform(1, 5, n_days),
        }))
    return pd.concat(dfs, ignore_index=True)


def test_registry_list():
    names = FactorRegistry.list()
    assert "momentum_5d" in names
    assert "rsi_14" in names
    assert len(names) >= 8


def test_registry_get():
    factor = FactorRegistry.get("momentum_5d")
    assert factor.name == "momentum_5d"
    assert factor.category == "price_volume"


def test_registry_list_by_category():
    pv = FactorRegistry.list(category="price_volume")
    tech = FactorRegistry.list(category="technical")
    assert "momentum_5d" in pv
    assert "rsi_14" in tech
    assert "momentum_5d" not in tech


def test_factor_compute():
    df = _make_market_df(1, 30)
    factor = FactorRegistry.get("momentum_5d")
    result = factor.compute(df[df["code"] == "000001.SZ"])
    assert len(result) == 30


def test_factor_compute_market():
    market_df = _make_market_df(3, 30)
    factor = FactorRegistry.get("vol_surprise")
    result = factor.compute_market(market_df)
    assert "date" in result.columns
    assert "code" in result.columns
    assert factor.name in result.columns
    assert result["code"].nunique() == 3


def test_compute_batch():
    market_df = _make_market_df(2, 30)
    result = FactorRegistry.compute_batch(["momentum_5d", "rsi_14"], market_df)
    assert "momentum_5d" in result.columns
    assert "rsi_14" in result.columns
