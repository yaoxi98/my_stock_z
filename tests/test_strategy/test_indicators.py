"""向量化滚动回归与原 polyfit 实现的等价性"""
import numpy as np
import pandas as pd
import pytest

from stockz.strategy.zhixing.indicators import (
    _rolling_ols_slope,
    _rolling_time_slope,
    compute_soft_factors,
)


@pytest.fixture
def sample():
    rng = np.random.default_rng(7)
    n = 260
    close = pd.Series(20 + np.cumsum(rng.normal(0.02, 0.6, n)))
    high = close * (1 + rng.uniform(0, 0.02, n))
    low = close * (1 - rng.uniform(0, 0.02, n))
    return pd.DataFrame({
        "date": pd.date_range("2024-01-01", periods=n, freq="B"),
        "code": "600000.SH",
        "open": close * (1 + rng.uniform(-0.01, 0.01, n)),
        "high": high, "low": low, "close": close,
        "volume": rng.uniform(1e6, 5e6, n),
        "amount": rng.uniform(1e8, 5e8, n),
        "pct_change": close.pct_change().fillna(0) * 100,
        "turnover": rng.uniform(0.5, 5, n),
    })


@pytest.mark.parametrize("window", [5, 20])
def test_time_slope_matches_polyfit(sample, window):
    y = sample["close"]
    got = _rolling_time_slope(y, window)
    ref = y.rolling(window, min_periods=window).apply(
        lambda s: float(np.polyfit(np.arange(len(s), dtype=float), s.values, 1)[0]),
        raw=False,
    )
    valid = ref.notna()
    assert valid.sum() > 100
    np.testing.assert_allclose(got[valid], ref[valid], rtol=1e-8, atol=1e-10)


def test_ols_slope_matches_polyfit(sample):
    x, y = sample["low"], sample["high"]
    got = _rolling_ols_slope(x, y, 18)
    ref = pd.Series([
        np.nan if i < 17 else float(np.polyfit(x.values[i - 17:i + 1], y.values[i - 17:i + 1], 1)[0])
        for i in range(len(x))
    ], index=x.index)
    valid = ref.notna()
    assert valid.sum() > 100
    np.testing.assert_allclose(got[valid], ref[valid], rtol=1e-8, atol=1e-12)


def test_ols_slope_nan_on_flat_input():
    flat = pd.Series([5.0] * 40)
    assert _rolling_ols_slope(flat, flat, 18).isna().all()


def test_soft_factors_has_no_inf(sample):
    df = compute_soft_factors(sample)
    num = df.select_dtypes("number")
    assert not np.isinf(num.to_numpy(dtype=float)).any()


def test_soft_factors_with_nonzero_index(sample):
    """生产环境里单股 DataFrame 保留全局索引，赋值不能错位"""
    shifted = sample.copy()
    shifted.index = range(1000, 1000 + len(shifted))

    out = compute_soft_factors(shifted)
    assert list(out.index) == list(shifted.index)
    # 前 17 行因窗口不足为 NaN，之后应有值
    assert int(out["rsrs_slope"].notna().sum()) >= len(out) - 17 - 1
    assert int(out["slope_close_5d"].notna().sum()) >= len(out) - 5 - 1
