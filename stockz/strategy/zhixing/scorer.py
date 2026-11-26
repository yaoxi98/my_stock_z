"""
可插拔评分器

当前实现：基于软约束的规则评分（RuleBasedScorer）
预留接口：ML评分（MLScorer），未来可接入现有 LightGBM 模型或新模型
"""

from abc import ABC, abstractmethod

import numpy as np
import pandas as pd

# ML 模型使用的特征列（与 indicators.compute_soft_factors 输出对齐）
FEATURE_COLS = [
    # 砖形图
    "red_brick_len",
    "prev_green_value",
    "brick_ratio",
    "brick_value",
    # 趋势
    "close_vs_trend",
    "close_vs_multi_ma",
    "trend_vs_multi_ma",
    # 量价
    "vol_price_corr",
    "upper_shadow_ratio",
    "pct_change",
    # 多周期动量
    "ret_5d",
    "ret_10d",
    "ret_20d",
    "ret_60d",
    # 量能
    "vol_ratio_5d",
    "vol_ratio_10d",
    # 波动率
    "realized_vol_20d",
    "atr_pct",
    # 价格位置
    "dist_from_high_20",
    "dist_from_high_60",
    "dist_from_high_252",
    # K线形态
    "lower_shadow_ratio",
    "body_ratio",
    # qlib Alpha158 风格
    "rsrs_slope",
    "skew_5d",
    "max_ret_5d",
    "min_ret_5d",
    "slope_close_5d",
    "slope_close_20d",
    # 市场环境（指数）
    "idx_ret_5d",
    "idx_ret_20d",
    "idx_vs_ma20",
    "idx_vs_ma60",
    "idx_vol_ratio",
    "idx_trend_line",
    "idx_multi_ma",
    "idx_trend_vs_multi",
]


class BaseScorer(ABC):
    """评分器抽象基类"""

    @abstractmethod
    def score(self, candidates: pd.DataFrame) -> pd.DataFrame:
        """
        对候选股打分，在 DataFrame 中新增 'score' 列

        Args:
            candidates: 已通过硬约束的股票，需含软约束指标列
        Returns:
            新增 score 列（[0, 1] 之间）的 DataFrame
        """


class RuleBasedScorer(BaseScorer):
    """
    规则评分器

    基于4个软约束维度综合打分：
    1. 量价配合    vol_price_corr    越高越好（权重 0.30）
    2. 涨幅适中    pct_change        3%左右最佳（权重 0.25）
    3. 低上影线    upper_shadow_ratio 越低越好（权重 0.25）
    4. 趋势距离    close_vs_trend    3-6% 最佳（权重 0.20）
    """

    def __init__(self, weights: dict | None = None):
        default_weights = {
            "volume_trend": 0.30,
            "pct_change_penalty": 0.25,
            "upper_shadow_penalty": 0.25,
            "trend_proximity": 0.20,
        }
        self.weights = weights or default_weights

    def score(self, candidates: pd.DataFrame) -> pd.DataFrame:
        df = candidates.copy()
        scores = pd.Series(0.0, index=df.index)

        # 1. 量价配合: vol_price_corr ∈ [-1, 1] → 归一化到 [0, 1]
        if "vol_price_corr" in df.columns:
            raw = df["vol_price_corr"].fillna(0.0).clip(-1, 1)
            normalized = (raw + 1) / 2
            scores += normalized * self.weights["volume_trend"]

        # 2. 涨幅适中: 高斯钟形函数，峰值在 3%，σ≈3%
        pct_col = "pct_change" if "pct_change" in df.columns else None
        if pct_col:
            pct = df[pct_col].fillna(0.0)
            pct_score = np.exp(-((pct - 3.0) ** 2) / 18.0)
            scores += pct_score * self.weights["pct_change_penalty"]

        # 3. 上影线惩罚: 上影线比率越低越好
        if "upper_shadow_ratio" in df.columns:
            shadow = df["upper_shadow_ratio"].fillna(0.0).clip(0, 1)
            scores += (1 - shadow) * self.weights["upper_shadow_penalty"]

        # 4. 趋势线距离: 3-6% 最佳（高斯钟形，峰值 4.5%）
        if "close_vs_trend" in df.columns:
            dist_pct = df["close_vs_trend"].fillna(0.05) * 100
            dist_score = np.exp(-((dist_pct - 4.5) ** 2) / 8.0)
            scores += dist_score * self.weights["trend_proximity"]

        df["score"] = scores.clip(0, 1)
        return df


class MLScorer(BaseScorer):
    """
    ML 评分器（预留接口）

    接受任何实现了 predict_proba(X) 的 sklearn 兼容模型。
    特征列从 candidates DataFrame 中按 feature_cols 提取。
    """

    def __init__(self, model, feature_cols: list):
        self.model = model
        self.feature_cols = feature_cols

    def score(self, candidates: pd.DataFrame) -> pd.DataFrame:
        df = candidates.copy()
        available = [c for c in self.feature_cols if c in df.columns]
        missing = [c for c in self.feature_cols if c not in df.columns]
        if missing:
            import warnings
            warnings.warn(f"MLScorer: 缺少特征列 {missing}，将用0填充", stacklevel=2)
        X = df[available].reindex(columns=self.feature_cols, fill_value=0).fillna(0)
        try:
            proba = self.model.predict_proba(X)[:, 1]
            df["score"] = np.clip(proba, 0, 1)
        except AttributeError:
            # XGBRanker 等排序模型只有 predict()，输出排序分（任意实数）
            # min-max 归一化到 [0, 1] 以保留相对排序
            raw = self.model.predict(X).astype(float)
            lo, hi = raw.min(), raw.max()
            if hi > lo:
                df["score"] = (raw - lo) / (hi - lo)
            else:
                df["score"] = 0.5
        return df


class CompositeScorer(BaseScorer):
    """
    组合评分器：多个评分器加权融合
    """

    def __init__(self, scorers_and_weights: list):
        """
        Args:
            scorers_and_weights: [(scorer, weight), ...]，weight 无需归一化
        """
        self.items = scorers_and_weights
        total = sum(w for _, w in self.items)
        self.items = [(s, w / total) for s, w in self.items]

    def score(self, candidates: pd.DataFrame) -> pd.DataFrame:
        combined = pd.Series(0.0, index=candidates.index)
        for scorer, weight in self.items:
            scored = scorer.score(candidates)
            combined += scored["score"] * weight
        df = candidates.copy()
        df["score"] = combined.clip(0, 1)
        return df


def create_scorer(scorer_type: str = "rule", **kwargs) -> BaseScorer:
    """
    评分器工厂函数

    Args:
        scorer_type: "rule" | "ml" | "composite"
        **kwargs:
            rule: weights (dict, 可选)
            ml:   model (必填), feature_cols (必填)
    """
    if scorer_type == "rule":
        return RuleBasedScorer(weights=kwargs.get("weights"))
    elif scorer_type == "ml":
        return MLScorer(
            model=kwargs["model"],
            feature_cols=kwargs["feature_cols"],
        )
    else:
        raise ValueError(f"未知评分器类型: {scorer_type!r}，可选: rule, ml")
