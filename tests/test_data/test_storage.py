"""Storage 写入层：行情 upsert 与换手率回填"""
import pandas as pd
import pytest

from stockz.data.storage import Storage


@pytest.fixture
def storage(tmp_path):
    return Storage(db_path=str(tmp_path / "t.db"))


def _daily(date, code, close, turnover=None):
    return pd.DataFrame({
        "date": [date],
        "code": [code],
        "open": [close],
        "high": [close],
        "low": [close],
        "close": [close],
        "volume": [1_000_000.0],
        "amount": [close * 1_000_000],
        "pct_change": [1.0],
        "turnover": [turnover],
    })


def test_save_daily_is_idempotent(storage):
    """重复写入同一 (code, date) 不报错、不产生重复行"""
    for _ in range(2):
        storage.save_daily(_daily("2024-01-02", "000001.SZ", 10.0))
    assert len(storage.list_codes()) == 1
    assert storage.get_latest_date("000001.SZ") == "2024-01-02"


def test_update_turnover_backfills_existing_rows(storage):
    storage.save_daily(_daily("2024-01-02", "000001.SZ", 10.0))
    storage.save_daily(_daily("2024-01-03", "000001.SZ", 10.5))

    n = storage.update_turnover(pd.DataFrame({
        "date": ["2024-01-02", "2024-01-03"],
        "code": ["000001.SZ", "000001.SZ"],
        "turnover": [1.25, 2.5],
    }))
    assert n == 2

    import sqlite3
    conn = sqlite3.connect(storage._db_path)
    try:
        rows = conn.execute(
            "SELECT date, turnover FROM stock_history ORDER BY date"
        ).fetchall()
    finally:
        conn.close()
    assert rows == [("2024-01-02", 1.25), ("2024-01-03", 2.5)]


def test_update_turnover_ignores_unknown_rows(storage):
    """没有对应行情行时不应报错，只回填能匹配上的"""
    storage.save_daily(_daily("2024-01-02", "000001.SZ", 10.0))
    n = storage.update_turnover(pd.DataFrame({
        "date": ["2024-01-02", "2024-01-02"],
        "code": ["000001.SZ", "999999.SZ"],
        "turnover": [1.0, 3.0],
    }))
    assert n == 1


def test_update_turnover_empty_is_noop(storage):
    assert storage.update_turnover(pd.DataFrame(columns=["date", "code", "turnover"])) == 0
