"""Storage 写入层：行情 upsert 与换手率回填"""
import sqlite3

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


def test_fresh_db_creates_stock_basic(tmp_path):
    """新建库必须自带 stock_basic，否则 ST 过滤会静默失效"""
    store = Storage(str(tmp_path / "fresh.db"))
    conn = sqlite3.connect(store._db_path)
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    finally:
        conn.close()
    assert "stock_basic" in tables


def test_save_stock_list_upsert(tmp_path):
    store = Storage(str(tmp_path / "basic.db"))
    df = pd.DataFrame({
        "code": ["000001.SZ", "600000.SH"],
        "name": ["平安银行", "*ST某某"],
        "area": ["深圳", "上海"],
        "industry": ["银行", "银行"],
        "list_date": ["19910403", "19991110"],
    })
    assert store.save_stock_list(df) == 2
    # 二次写入同名代码应覆盖而不是报错
    df.loc[0, "name"] = "平安银行(新)"
    assert store.save_stock_list(df) == 2

    conn = sqlite3.connect(store._db_path)
    try:
        rows = conn.execute("SELECT code, name FROM stock_basic ORDER BY code").fetchall()
        st = conn.execute("SELECT COUNT(*) FROM stock_basic WHERE name LIKE '%ST%'").fetchone()[0]
    finally:
        conn.close()
    assert rows == [("000001.SZ", "平安银行(新)"), ("600000.SH", "*ST某某")]
    assert st == 1


def test_stock_basic_migration_adds_missing_columns(tmp_path):
    """老库 stock_basic 缺 area 列时应自动补列"""
    db = str(tmp_path / "old.db")
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE stock_basic (code TEXT PRIMARY KEY, name TEXT, industry TEXT, market TEXT, list_date TEXT)")
    conn.execute("INSERT INTO stock_basic VALUES ('000001.SZ','平安银行','银行',NULL,'19910403')")
    conn.commit()
    conn.close()

    Storage(db)  # __init__ 会触发建表 + 迁移
    conn = sqlite3.connect(db)
    try:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(stock_basic)")}
    finally:
        conn.close()
    assert "area" in cols
