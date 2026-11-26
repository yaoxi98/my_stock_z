"""前复权批量计算：正确性 + 只读窗口因子的行为"""
import sqlite3

import pandas as pd
import pytest

from stockz.data.sqlite_repo import SQLiteDataRepo


@pytest.fixture
def repo(tmp_path):
    """3 只股票，adj_factor 中途除权；第 4 只只在窗口之前有因子"""
    db = str(tmp_path / "qfq.db")
    conn = sqlite3.connect(db)
    conn.execute("""CREATE TABLE stock_history (
        date TEXT, code TEXT, open REAL, high REAL, low REAL, close REAL,
        volume REAL, amount REAL, pct_change REAL, turnover REAL,
        PRIMARY KEY (code, date))""")
    conn.execute("""CREATE TABLE adj_factor (
        date TEXT, code TEXT, adj_factor REAL, PRIMARY KEY (code, date))""")
    conn.execute("""CREATE TABLE index_history (
        date TEXT, code TEXT, close REAL, volume REAL, PRIMARY KEY (code, date))""")

    dates = ["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05"]
    # 600000.SH: 窗口内除权（1.0 -> 2.0）；600001.SH: 无除权；600002.SH: 窗口前有因子
    factors = {
        "600000.SH": {"2024-01-02": 1.0, "2024-01-03": 1.0, "2024-01-04": 2.0, "2024-01-05": 2.0},
        "600001.SH": dict.fromkeys(dates, 1.5),
        "600002.SH": {},
    }
    for code in ("600000.SH", "600001.SH", "600002.SH"):
        for i, d in enumerate(dates):
            conn.execute("INSERT INTO stock_history VALUES (?,?,?,?,?,?,?,?,?,?)",
                         (d, code, 10.0 + i, 10.5 + i, 9.5 + i, 10.2 + i, 1e6, 1e7, 1.0, 2.0))
        for d, f in factors[code].items():
            conn.execute("INSERT INTO adj_factor VALUES (?,?,?)", (d, code, f))
    # 600002.SH 只有窗口之前的因子
    conn.execute("INSERT INTO adj_factor VALUES (?,?,?)", ("2023-12-29", "600002.SH", 3.0))
    conn.commit()
    conn.close()
    return SQLiteDataRepo(db)


def test_qfq_uses_ratio_to_latest_factor(repo):
    df = repo.get_market_history(None, "2024-01-02", "2024-01-05", adj=True)
    row = df[(df["code"] == "600000.SH") & (df["date"] == "2024-01-02")].iloc[0]
    # 原始 close 10.2，因子 1.0，最新因子 2.0 -> 10.2 * 0.5
    assert row["close"] == pytest.approx(5.1, abs=1e-6)


def test_qfq_constant_factor_keeps_prices(repo):
    df = repo.get_market_history(None, "2024-01-02", "2024-01-05", adj=True)
    row = df[(df["code"] == "600001.SH") & (df["date"] == "2024-01-04")].iloc[0]
    assert row["close"] == pytest.approx(12.2, abs=1e-6)


def test_qfq_falls_back_to_factor_before_window(repo):
    """窗口内无因子记录时，用窗口前最后一个因子兜底，不能留成原始价"""
    df = repo.get_market_history(None, "2024-01-02", "2024-01-05", adj=True)
    row = df[(df["code"] == "600002.SH") & (df["date"] == "2024-01-03")].iloc[0]
    assert row["close"] == pytest.approx(11.2, abs=1e-6)


def test_qfq_only_reads_window_factors(repo, monkeypatch):
    """确认批量复权只读窗口内的因子，不再全量读取"""
    seen = {}
    original = pd.read_sql

    def spy(sql, conn, params=None, **kw):
        if "FROM adj_factor" in sql and "BETWEEN" in sql:
            seen["windowed"] = True
        if "FROM adj_factor" in sql and "BETWEEN" not in sql and "MAX(date)" not in sql:
            seen["full_scan"] = sql
        return original(sql, conn, params=params, **kw)

    monkeypatch.setattr(pd, "read_sql", spy)
    repo.get_market_history(None, "2024-01-02", "2024-01-05", adj=True)
    assert seen.get("windowed") is True
    assert "full_scan" not in seen, f"仍在全量读取因子: {seen.get('full_scan')}"
