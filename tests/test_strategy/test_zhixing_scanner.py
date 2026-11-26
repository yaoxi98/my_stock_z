from unittest.mock import MagicMock

import numpy as np
import pandas as pd

from stockz.strategy.zhixing.indicators import (
    compute_all_indicators,
    compute_brick,
    compute_trend_lines,
)


def _make_stock_df(n=60, base_price=10.0):
    """Create a realistic stock DataFrame"""
    dates = pd.date_range("2024-01-02", periods=n, freq="B")
    np.random.seed(42)
    returns = np.random.normal(0.001, 0.02, n)
    close = base_price * np.cumprod(1 + returns)
    high = close * (1 + np.abs(np.random.normal(0, 0.01, n)))
    low = close * (1 - np.abs(np.random.normal(0, 0.01, n)))
    open_p = close * (1 + np.random.normal(0, 0.005, n))
    
    return pd.DataFrame({
        "date": dates,
        "code": "000001.SZ",
        "open": open_p,
        "high": high,
        "low": low,
        "close": close,
        "volume": np.random.randint(500000, 2000000, n).astype(float),
        "amount": close * np.random.randint(500000, 2000000, n),
        "pct_change": np.concatenate([[0], np.diff(close) / close[:-1] * 100]),
        "turnover": np.random.uniform(1, 5, n),
    })


def test_compute_brick():
    df = _make_stock_df()
    result = compute_brick(df)
    assert "brick_value" in result.columns
    assert "cc" in result.columns
    assert "red_brick_len" in result.columns
    assert len(result) == len(df)


def test_compute_trend_lines():
    df = _make_stock_df()
    result = compute_trend_lines(df, ma_periods=[14, 28, 57, 114])
    assert "trend_line" in result.columns
    assert "multi_ma_line" in result.columns


def test_compute_all_indicators():
    df = _make_stock_df()
    result = compute_all_indicators(df, ma_periods=[14, 28, 57, 114])
    expected_cols = ["brick_value", "cc", "trend_line", "multi_ma_line",
                     "vol_price_corr", "upper_shadow_ratio", "max_vol_30d_is_bearish"]
    for col in expected_cols:
        assert col in result.columns, f"Missing column: {col}"


def test_scorer_rule_based():
    from stockz.strategy.zhixing.scorer import RuleBasedScorer
    df = _make_stock_df()
    df["vol_price_corr"] = 0.5
    df["upper_shadow_ratio"] = 0.2
    df["close_vs_trend"] = 0.04
    scorer = RuleBasedScorer()
    result = scorer.score(df)
    assert "score" in result.columns
    assert (result["score"] >= 0).all()
    assert (result["score"] <= 1).all()


def test_zhixing_scanner_scan():
    """Test ZhixingScanner.scan() with mock DataRepo"""
    from stockz.strategy.zhixing.scanner import ZhixingScanner
    
    # Create mock data_repo
    data_repo = MagicMock()
    
    # Market history: 3 stocks x 60 days
    dfs = []
    for code in ["000001.SZ", "000002.SZ", "600519.SH"]:
        df = _make_stock_df(60, base_price=10 + hash(code) % 20)
        df["code"] = code
        dfs.append(df)
    market_df = pd.concat(dfs, ignore_index=True)
    data_repo.get_market_history.return_value = market_df
    
    # Index history
    dates = pd.date_range("2024-01-02", periods=60, freq="B")
    index_df = pd.DataFrame({
        "date": dates,
        "close": np.linspace(3500, 3600, 60),
        "volume": np.full(60, 5000000.0),
    }).set_index("date")
    data_repo.get_index_history.return_value = index_df
    
    # Stock list (no ST stocks)
    data_repo.get_stock_list.return_value = pd.DataFrame({
        "code": ["000001.SZ", "000002.SZ", "600519.SH"],
        "name": ["平安银行", "万科A", "贵州茅台"],
    })
    
    config = {
        "brick": {"window": 4, "threshold": 4.0},
        "trend_line": {"ema_period": 10, "ma_periods": [14, 28, 57, 114]},
        "scanner": {
            "red_brick_ratio": 0.7, "min_red_brick_len": 0.0,
            "max_pct_change": None, "top_n": 5, "lookback_days": 120,
        },
        "universe": {
            "min_price": 3.0, "min_amount_20d": 0,
            "exclude_boards": ["star", "bj"], "exclude_st": True,
        },
    }
    
    scanner = ZhixingScanner(config)
    signals = scanner.scan("2024-02-15", "2024-03-28", data_repo)
    
    # signals may be empty (random data unlikely to trigger CC), but should have correct schema
    assert isinstance(signals, pd.DataFrame)
    if not signals.empty:
        assert "date" in signals.columns
        assert "code" in signals.columns
        assert "score" in signals.columns
