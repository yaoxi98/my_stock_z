"""策略配置接线：scorer.type / market_timing"""
import pandas as pd
import pytest

from stockz.strategy.zhixing import ZhixingScanner
from stockz.strategy.zhixing.scorer import MLScorer, RuleBasedScorer


class _DummyModel:
    """仅用于 joblib 落盘测试的假模型"""

    def predict_proba(self, X):
        return [[0.5, 0.5]] * len(X)


def _cfg(**over):
    cfg = {
        "scanner": {"universe": {"exclude_st": False, "exclude_boards": []}},
        "scorer": {"type": "rule"},
        "market_timing": {"index_code": "000300.SH", "enabled": True},
    }
    cfg.update(over)
    return cfg


def test_market_timing_read_from_config():
    sc = ZhixingScanner(_cfg(market_timing={"index_code": "000905.SH", "enabled": False}))
    assert sc.index_code == "000905.SH"
    assert sc.market_timing_enabled is False


def test_market_timing_defaults():
    sc = ZhixingScanner(_cfg(market_timing={}))
    assert sc.index_code == "000300.SH"
    assert sc.market_timing_enabled is True


def test_scorer_type_rule_ignores_ml_model(tmp_path):
    """哪怕配了模型文件，type=rule 也必须用规则评分器"""
    model = tmp_path / "m.pkl"
    model.write_bytes(b"not-a-real-model")
    sc = ZhixingScanner(_cfg(scanner={"ml_model_path": str(model),
                                      "universe": {"exclude_st": False, "exclude_boards": []}}))
    assert isinstance(sc.scorer, RuleBasedScorer)


def test_scorer_type_ml_with_missing_model_falls_back():
    sc = ZhixingScanner(_cfg(scorer={"type": "ml"},
                             scanner={"ml_model_path": "/nope/model.pkl",
                                      "universe": {"exclude_st": False, "exclude_boards": []}}))
    assert isinstance(sc.scorer, RuleBasedScorer)


def test_scorer_type_ml_without_path_falls_back():
    sc = ZhixingScanner(_cfg(scorer={"type": "ml"}))
    assert isinstance(sc.scorer, RuleBasedScorer)


def test_unknown_scorer_type_falls_back_to_rule():
    sc = ZhixingScanner(_cfg(scorer={"type": "magic"}))
    assert isinstance(sc.scorer, RuleBasedScorer)


def test_scorer_type_ml_loads_real_model(tmp_path):
    """用一个真实的 joblib 对象验证 type=ml 会走 MLScorer"""
    pytest.importorskip("joblib")
    import joblib

    model_path = tmp_path / "m.pkl"
    joblib.dump(_DummyModel(), model_path)

    sc = ZhixingScanner(_cfg(scorer={"type": "ml"},
                             scanner={"ml_model_path": str(model_path),
                                      "universe": {"exclude_st": False, "exclude_boards": []}}))
    assert isinstance(sc.scorer, MLScorer)


def test_market_timing_disabled_skips_index_features():
    """enabled=false 时不应再去加载指数特征"""
    sc = ZhixingScanner(_cfg(market_timing={"index_code": "000300.SH", "enabled": False}))

    called = {"n": 0}

    def fake_load(*a, **kw):
        called["n"] += 1
        return pd.DataFrame()

    sc._load_index_features = fake_load
    sc.scorer = RuleBasedScorer()

    market = pd.DataFrame({
        "date": pd.to_datetime(["2024-01-02", "2024-01-03"] * 2),
        "code": ["600000.SH"] * 2 + ["600001.SH"] * 2,
        "open": 10.0, "high": 10.1, "low": 9.9, "close": 10.0,
        "volume": 1e6, "amount": 1e7, "pct_change": 0.0, "turnover": 1.0,
    })
    sc.compute_all_indicators = lambda df: df.assign(
        multi_ma_line=9.0, trend_line=9.5, cc=True, red_brick_len=1.0,
        prev_green_value=0.5, amount_ma20=1e7, pct_change=0.0,
    )
    sc.scan_signals("2024-01-02", "2024-01-03", data_repo=object(), precomputed_df=market)
    assert called["n"] == 0
