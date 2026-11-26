"""SwingExecutor 的两个可配置参数：timeout_days / day3_not_up_exit"""
import sqlite3

import numpy as np
import pandas as pd
import pytest

from stockz.backtest import BacktestEngine
from stockz.backtest.executors import SwingExecutor


@pytest.fixture
def repo_db(tmp_path):
    """3 只股票 × 40 个交易日，价格随机小幅波动"""
    db = str(tmp_path / "bt.db")
    conn = sqlite3.connect(db)
    conn.execute("""CREATE TABLE stock_history (
        date TEXT, code TEXT, open REAL, high REAL, low REAL, close REAL,
        volume REAL, amount REAL, pct_change REAL, turnover REAL,
        PRIMARY KEY (code, date))""")
    conn.execute("""CREATE TABLE adj_factor (
        date TEXT, code TEXT, adj_factor REAL, PRIMARY KEY (code, date))""")
    conn.execute("""CREATE TABLE index_history (
        date TEXT, code TEXT, close REAL, volume REAL, PRIMARY KEY (code, date))""")

    dates = pd.date_range("2024-03-01", periods=40, freq="B").strftime("%Y-%m-%d").tolist()
    np.random.seed(1)
    for j, code in enumerate(["600000.SH", "600001.SH", "600002.SH"]):
        price = 10.0 + j
        for d in dates:
            price *= 1 + np.random.normal(0.001, 0.004)
            conn.execute("INSERT INTO stock_history VALUES (?,?,?,?,?,?,?,?,?,?)",
                         (d, code, price, price * 1.005, price * 0.995, price,
                          1_000_000, price * 5_000_000, 0.1, 2.0))
            conn.execute("INSERT INTO adj_factor VALUES (?,?,?)", (d, code, 10.0))
    for d in dates:
        conn.execute("INSERT INTO index_history VALUES (?,?,?,?)", (d, "000300.SH", 3500.0, 8_000_000))
    conn.commit()
    conn.close()

    from stockz.data.sqlite_repo import SQLiteDataRepo
    return SQLiteDataRepo(db)


def _signals():
    return pd.DataFrame({
        "date": ["2024-03-04"] * 3,
        "code": ["600000.SH", "600001.SH", "600002.SH"],
        "score": [0.9, 0.8, 0.7],
    })


def _run(repo_db, **params):
    engine = BacktestEngine({"cash": 1_000_000, "slippage": 0.0,
                             "commission": {"rate": 0.0, "stamp_tax": 0.0, "min_fee": 0.0}})
    return engine.run(_signals(), repo_db, executor_cls=SwingExecutor,
                      start="2024-03-01", end="2024-04-30", use_coc=True, **params)


def test_timeout_days_default_four(repo_db):
    """默认 4 天：不应出现超过第 4 天的持仓"""
    res = _run(repo_db)
    if res.closed_trades.empty:
        pytest.skip("样本内没有触发卖出")
    reasons = set(res.closed_trades["sell_reason"])
    assert reasons <= {"stop_loss", "timeout_day3", "timeout_day4"}, reasons


def test_timeout_days_is_configurable(repo_db):
    """timeout_days=2：卖出原因应为 timeout_day1 / timeout_day2"""
    res = _run(repo_db, timeout_days=2, day3_not_up_exit=False)
    if res.closed_trades.empty:
        pytest.skip("样本内没有触发卖出")
    reasons = set(res.closed_trades["sell_reason"])
    assert reasons <= {"stop_loss", "timeout_day2"}, reasons


def test_day3_not_up_exit_can_be_disabled(repo_db):
    """关闭 day3_not_up_exit 后不应再出现 timeout_day3"""
    res = _run(repo_db, timeout_days=4, day3_not_up_exit=False)
    if res.closed_trades.empty:
        pytest.skip("样本内没有触发卖出")
    reasons = set(res.closed_trades["sell_reason"])
    assert "timeout_day3" not in reasons, reasons
    assert reasons <= {"stop_loss", "timeout_day4"}, reasons


def test_hold_days_never_exceed_timeout(repo_db):
    """持仓交易日数不超过 timeout_days"""
    res = _run(repo_db, timeout_days=2, day3_not_up_exit=False)
    if res.closed_trades.empty:
        pytest.skip("样本内没有触发卖出")
    days = sorted(set(repo_db.get_history("600000.SH", "2024-03-01", "2024-04-30").index))
    for _, row in res.closed_trades.iterrows():
        hold = days.index(pd.Timestamp(row["sell_date"])) - days.index(pd.Timestamp(row["buy_date"]))
        assert hold <= 2, (row["buy_date"], row["sell_date"], hold)
