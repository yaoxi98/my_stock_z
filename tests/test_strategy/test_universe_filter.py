"""股票池过滤：成交额单位、板块排除、ST 排除"""
import pandas as pd

from stockz.strategy.zhixing.scanner import ZhixingScanner


def _scanner(**universe):
    cfg = {
        "scanner": {"universe": {"min_price": 3.0, "exclude_boards": [],
                                 "exclude_st": False, **universe}},
    }
    return ZhixingScanner(cfg)


def _df(amounts_kyuan, prices=None):
    """amount_ma20 按 tushare 口径：千元"""
    n = len(amounts_kyuan)
    return pd.DataFrame({
        "code": [f"60000{i}.SH" for i in range(n)],
        "close": prices if prices is not None else [10.0] * n,
        "amount_ma20": amounts_kyuan,
    })


def test_min_amount_is_compared_in_yuan():
    """配置里的 min_amount_20d 是「元」，tushare amount 是「千元」，需要换算后比较"""
    sc = _scanner(min_amount_20d=30_000_000)   # 3000 万元/日
    df = _df([30_000, 29_999, 100_000])        # 3000万、2999万、1亿
    out = sc._apply_universe_filter(df)
    assert len(out) == 2, "3000万整与1亿应通过，2999万应被剔除"


def test_min_amount_uses_raw_amount_when_no_ma20():
    """没有 amount_ma20 时退回用当日 amount，单位同样是千元"""
    sc = _scanner(min_amount_20d=30_000_000)
    df = pd.DataFrame({
        "code": ["600000.SH", "600001.SH"],
        "close": [10.0, 10.0],
        "amount": [30_000, 29_000],
    })
    assert len(sc._apply_universe_filter(df)) == 1


def test_min_price_filter():
    sc = _scanner()
    df = _df([50_000, 50_000], prices=[3.0, 2.99])
    assert len(sc._apply_universe_filter(df)) == 1


def test_exclude_boards():
    sc = _scanner(exclude_boards=["star", "bj"])
    df = pd.DataFrame({
        "code": ["600000.SH", "688981.SH", "830799.BJ"],
        "close": [10.0, 10.0, 10.0],
        "amount_ma20": [50_000, 50_000, 50_000],
    })
    out = sc._apply_universe_filter(df)
    assert out["code"].tolist() == ["600000.SH"]


def test_exclude_st_uses_repo_list():
    sc = _scanner(exclude_st=True)

    class FakeRepo:
        def get_stock_list(self):
            return pd.DataFrame({"code": ["600000.SH", "600001.SH"],
                                 "name": ["浦发银行", "ST某某"]})

    df = pd.DataFrame({
        "code": ["600000.SH", "600001.SH"],
        "close": [10.0, 10.0],
        "amount_ma20": [50_000, 50_000],
    })
    out = sc._apply_universe_filter(df, data_repo=FakeRepo())
    assert out["code"].tolist() == ["600000.SH"]


def test_warns_when_stock_basic_empty(caplog):
    """stock_basic 为空（新库未拉股票列表）时必须告警，不能静默跳过 ST 过滤"""

    class EmptyRepo:
        def get_stock_list(self):
            return pd.DataFrame()

    sc = ZhixingScanner({"scanner": {"universe": {"exclude_st": True}, "trend_line": {}},
                         "universe": {"exclude_st": True, "min_price": 2.0,
                                      "min_amount_20d": 0, "exclude_boards": []}})
    df = pd.DataFrame({"code": ["600000.SH"], "close": [10.0], "amount_ma20": [1e7]})

    import logging
    with caplog.at_level(logging.WARNING, logger="stockz.strategy.zhixing.scanner"):
        sc._apply_universe_filter(df, data_repo=EmptyRepo())
    assert any("stock_basic" in r.message for r in caplog.records)
