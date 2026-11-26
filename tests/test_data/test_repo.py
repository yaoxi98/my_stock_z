"""SQLiteDataRepo 与 calendar 模块测试"""
import sqlite3

import pandas as pd
import pytest


@pytest.fixture
def fixture_db(tmp_path):
    db_path = str(tmp_path / "test.db")
    conn = sqlite3.connect(db_path)
    # Create tables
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

    # Insert 30 days of data for 2 stocks
    dates = pd.date_range("2024-01-02", periods=30, freq="B").strftime("%Y-%m-%d").tolist()
    for code in ["000001.SZ", "600519.SH"]:
        base_price = 10.0 if code == "000001.SZ" else 1800.0
        for i, d in enumerate(dates):
            price = base_price * (1 + i * 0.01)
            conn.execute(
                "INSERT INTO stock_history VALUES (?,?,?,?,?,?,?,?,?,?)",
                (d, code, round(price * 0.99, 4), round(price * 1.02, 4),
                 round(price * 0.98, 4), round(price, 4),
                 1000000, round(price * 1000000, 2), 1.0, 2.5),
            )
            conn.execute(
                "INSERT INTO adj_factor VALUES (?,?,?)",
                (d, code, 10.0 + i * 0.01),
            )

    # Index data
    for i, d in enumerate(dates):
        conn.execute(
            "INSERT INTO index_history VALUES (?,?,?,?)",
            (d, "000300.SH", 3500 + i * 10, 5000000),
        )

    conn.commit()
    conn.close()
    return db_path


# ------------------------------------------------------------------
# SQLiteDataRepo tests
# ------------------------------------------------------------------


class TestGetHistory:
    def test_adj_returns_data(self, fixture_db):
        from stockz.data.sqlite_repo import SQLiteDataRepo

        repo = SQLiteDataRepo(fixture_db)
        df = repo.get_history("000001.SZ", "2024-01-02", "2024-02-15", adj=True)
        assert not df.empty
        assert "open" in df.columns
        assert "close" in df.columns
        # Index should be datetime
        assert df.index.name == "date"

    def test_no_adj_differs(self, fixture_db):
        from stockz.data.sqlite_repo import SQLiteDataRepo

        repo = SQLiteDataRepo(fixture_db)
        df_adj = repo.get_history("000001.SZ", "2024-01-02", "2024-02-15", adj=True)
        df_raw = repo.get_history("000001.SZ", "2024-01-02", "2024-02-15", adj=False)
        # With increasing adj_factor, adj prices should differ from raw
        assert not df_adj.equals(df_raw)

    def test_empty_range(self, fixture_db):
        from stockz.data.sqlite_repo import SQLiteDataRepo

        repo = SQLiteDataRepo(fixture_db)
        df = repo.get_history("000001.SZ", "2020-01-01", "2020-01-31", adj=True)
        assert df.empty


class TestGetMarketHistory:
    def test_all_codes(self, fixture_db):
        from stockz.data.sqlite_repo import SQLiteDataRepo

        repo = SQLiteDataRepo(fixture_db)
        df = repo.get_market_history(None, "2024-01-02", "2024-02-15", adj=True)
        assert "code" in df.columns
        assert set(df["code"].unique()) == {"000001.SZ", "600519.SH"}

    def test_specific_codes(self, fixture_db):
        from stockz.data.sqlite_repo import SQLiteDataRepo

        repo = SQLiteDataRepo(fixture_db)
        df = repo.get_market_history(
            ["000001.SZ"], "2024-01-02", "2024-02-15", adj=False
        )
        assert set(df["code"].unique()) == {"000001.SZ"}


class TestGetIndexHistory:
    def test_returns_data(self, fixture_db):
        from stockz.data.sqlite_repo import SQLiteDataRepo

        repo = SQLiteDataRepo(fixture_db)
        df = repo.get_index_history("000300.SH", "2024-01-02", "2024-02-15")
        assert not df.empty
        assert "close" in df.columns
        assert df.index.name == "date"


# ------------------------------------------------------------------
# Calendar tests
# ------------------------------------------------------------------


class TestCalendar:
    def test_format_stock_code_sz(self):
        from stockz.data.calendar import format_stock_code

        assert format_stock_code("000001") == "000001.SZ"
        assert format_stock_code("300123") == "300123.SZ"

    def test_format_stock_code_sh(self):
        from stockz.data.calendar import format_stock_code

        assert format_stock_code("600519") == "600519.SH"
        assert format_stock_code("510050") == "510050.SH"

    def test_format_stock_code_bj(self):
        from stockz.data.calendar import format_stock_code

        assert format_stock_code("430047") == "430047.BJ"
        assert format_stock_code("830946") == "830946.BJ"

    def test_format_stock_code_with_suffix(self):
        from stockz.data.calendar import format_stock_code

        assert format_stock_code("000001.SZ") == "000001.SZ"
        assert format_stock_code("600519.SH") == "600519.SH"

    def test_get_pure_code(self):
        from stockz.data.calendar import get_pure_code

        assert get_pure_code("000001.SZ") == "000001"
        assert get_pure_code("600519") == "600519"

    def test_get_market(self):
        from stockz.data.calendar import get_market

        assert get_market("000001.SZ") == "SZ"
        assert get_market("600519.SH") == "SH"
        assert get_market("430047") == "BJ"

    def test_is_trading_day_weekend(self):
        from datetime import datetime

        from stockz.data.calendar import is_trading_day

        # 2024-01-06 is Saturday
        sat = datetime(2024, 1, 6)
        assert is_trading_day(sat) is False

    def test_is_trading_day_weekday(self):
        from datetime import datetime

        from stockz.data.calendar import is_trading_day

        # 2024-01-08 is Monday (not a holiday)
        mon = datetime(2024, 1, 8)
        assert is_trading_day(mon) is True
