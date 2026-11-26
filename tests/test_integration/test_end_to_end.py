"""端到端集成测试"""
import sqlite3

import numpy as np
import pandas as pd
import pytest


@pytest.fixture
def fixture_db(tmp_path):
    """10只股票 × 60天模拟数据"""
    db_path = str(tmp_path / "test.db")
    conn = sqlite3.connect(db_path)
    conn.execute("""CREATE TABLE stock_history (
        date TEXT NOT NULL, code TEXT NOT NULL, open REAL, high REAL, low REAL,
        close REAL, volume REAL, amount REAL, pct_change REAL, turnover REAL,
        PRIMARY KEY (code, date))""")
    conn.execute("""CREATE TABLE adj_factor (
        date TEXT NOT NULL, code TEXT NOT NULL, adj_factor REAL NOT NULL,
        PRIMARY KEY (code, date))""")
    conn.execute("""CREATE TABLE index_history (
        date TEXT NOT NULL, code TEXT NOT NULL, close REAL, volume REAL,
        PRIMARY KEY (code, date))""")
    conn.execute("""CREATE TABLE stock_basic (
        code TEXT PRIMARY KEY, name TEXT)""")

    dates = pd.date_range("2024-01-02", periods=60, freq="B").strftime("%Y-%m-%d").tolist()
    codes = [f"00000{i}.SZ" for i in range(1, 6)] + [f"60051{i}.SH" for i in range(1, 6)]
    names = ["平安银行", "万科A", "国农科技", "世纪星源", "深振业",
             "贵州茅台", "五粮液", "中国石化", "农业银行", "工商银行"]

    np.random.seed(42)
    for j, code in enumerate(codes):
        base = 10.0 + j * 5
        conn.execute("INSERT INTO stock_basic VALUES (?,?)", (code, names[j]))
        for i, d in enumerate(dates):
            ret = np.random.normal(0.002, 0.03)
            price = base * (1 + ret * (i + 1) / 10)
            high = price * (1 + abs(np.random.normal(0, 0.015)))
            low = price * (1 - abs(np.random.normal(0, 0.015)))
            pct = np.random.normal(0, 3)
            conn.execute("INSERT INTO stock_history VALUES (?,?,?,?,?,?,?,?,?,?)",
                (d, code, price*0.995, high, low, price, 1500000+j*100000, price*1500000, pct, 3.0))
            conn.execute("INSERT INTO adj_factor VALUES (?,?,?)", (d, code, 10.0))

    for i, d in enumerate(dates):
        conn.execute("INSERT INTO index_history VALUES (?,?,?,?)",
            (d, "000300.SH", 3500 + i * 5, 8000000))

    conn.commit()
    conn.close()
    return db_path


def test_import_all():
    """验证所有核心模块可正常导入，且公共符号可访问"""
    import importlib

    expected = {
        "stockz.data": ["get_history", "get_repo", "init_repo"],
        "stockz.strategy.zhixing": ["ZhixingScanner"],
        "stockz.backtest": ["BacktestEngine", "BacktestResult"],
        "stockz.backtest.executors": [
            "FixedHoldExecutor",
            "SwingExecutor",
            "TrailingStopExecutor",
        ],
        "stockz.factor": ["BaseFactor", "FactorRegistry", "FactorValidator"],
        "stockz.research": ["ExperimentTracker", "RealtimeMonitor"],
    }
    for module_name, attrs in expected.items():
        module = importlib.import_module(module_name)
        for attr in attrs:
            assert hasattr(module, attr), f"{module_name} 缺少公共符号 {attr}"


def test_data_layer(fixture_db):
    """数据层基本功能"""
    from stockz.data.sqlite_repo import SQLiteDataRepo
    repo = SQLiteDataRepo(fixture_db)

    df = repo.get_history("000001.SZ", "2024-01-02", "2024-03-28")
    assert not df.empty
    assert "close" in df.columns

    market = repo.get_market_history(None, "2024-02-01", "2024-03-01")
    assert market["code"].nunique() == 10

    idx = repo.get_index_history("000300.SH", "2024-01-02", "2024-03-28")
    assert not idx.empty


def test_scanner_with_real_data(fixture_db):
    """Scanner 完整流程"""
    from stockz.data.sqlite_repo import SQLiteDataRepo
    from stockz.strategy.zhixing import ZhixingScanner

    repo = SQLiteDataRepo(fixture_db)
    config = {
        "brick": {"window": 4, "threshold": 4.0},
        "trend_line": {"ema_period": 10, "ma_periods": [14, 28, 57, 114]},
        "scanner": {
            "red_brick_ratio": 0.7, "min_red_brick_len": 0.0,
            "max_pct_change": None, "top_n": 10, "lookback_days": 30,
        },
        "universe": {
            "min_price": 1.0, "min_amount_20d": 0,
            "exclude_boards": [], "exclude_st": False,
        },
    }
    scanner = ZhixingScanner(config)
    signals = scanner.scan("2024-02-15", "2024-03-28", repo)

    assert isinstance(signals, pd.DataFrame)
    if not signals.empty:
        assert {"date", "code", "score"}.issubset(signals.columns)


def test_factor_validation(fixture_db):
    """因子验证流程"""
    from stockz.data.sqlite_repo import SQLiteDataRepo
    from stockz.factor import FactorRegistry, FactorValidator

    repo = SQLiteDataRepo(fixture_db)
    factor = FactorRegistry.get("momentum_5d")
    validator = FactorValidator(factor, repo)
    report = validator.run("2024-02-01", "2024-03-20", horizon=3)

    assert report.ic_mean is not None
    assert report.icir is not None


def test_experiment_tracker(tmp_path):
    """实验追踪"""
    from stockz.research.experiment import ExperimentTracker

    tracker = ExperimentTracker("zhixing", base_dir=str(tmp_path))

    ctx = tracker.new_run({"test_param": 1}, tag="integration-test")
    assert ctx.run_dir.exists()

    runs = tracker.list_runs()
    assert len(runs) == 1
