#!/usr/bin/env python3
"""ML 模型训练：导出训练数据 + 训练 XGBoost"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np
import pandas as pd
from stockz.data.api import get_repo
from stockz.strategy.zhixing import ZhixingScanner
from stockz.strategy.zhixing.scorer import FEATURE_COLS
from stockz.strategy.zhixing.indicators import compute_all_indicators
from stockz.utils.config import load_strategy_config, get_db_path
from stockz.utils.logger import get_logger

logger = get_logger(__name__)


def export_training_data(start: str, end: str, config: dict, data_repo, output_path: str):
    """生成带标签的训练数据"""
    scanner = ZhixingScanner(config)
    signals = scanner.scan(start, end, data_repo)
    if signals.empty:
        logger.error("无信号，无法导出训练数据")
        return None

    logger.info(f"获取训练数据: {len(signals)} 条信号")
    # For each signal, compute 4-day forward return as label
    # Simplified: use market data to compute labels
    market_df = data_repo.get_market_history(None, start, end, adj=True)
    if "date" not in market_df.columns:
        market_df = market_df.reset_index()
    market_df["date"] = pd.to_datetime(market_df["date"]).dt.strftime("%Y-%m-%d")

    # Compute forward returns per stock
    market_df = market_df.sort_values(["code", "date"])
    market_df["fwd_4d"] = market_df.groupby("code")["close"].transform(
        lambda s: s.shift(-4) / s - 1
    )

    # Merge with signals
    signals["date"] = signals["date"].astype(str)[:10]
    merged = signals.merge(
        market_df[["date", "code", "fwd_4d"]].drop_duplicates(),
        on=["date", "code"], how="left"
    )
    merged["label"] = (merged["fwd_4d"] > 0).astype(int)
    merged = merged.dropna(subset=["fwd_4d"])

    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    merged.to_csv(output_path, index=False)
    logger.info(f"训练数据已保存: {output_path} ({len(merged)} 条)")
    return merged


def train_xgboost(data_path: str, model_output: str):
    """训练 XGBoost 分类器"""
    try:
        from xgboost import XGBClassifier
        import joblib
    except ImportError:
        logger.error("请安装: pip install xgboost")
        return

    df = pd.read_csv(data_path)
    available_features = [c for c in FEATURE_COLS if c in df.columns]
    X = df[available_features].fillna(0)
    y = df["label"]

    model = XGBClassifier(
        n_estimators=300, max_depth=4, learning_rate=0.05,
        subsample=0.8, colsample_bytree=0.8, random_state=42,
    )
    model.fit(X, y)

    Path(model_output).parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(model, model_output)
    logger.info(f"模型已保存: {model_output}")


def main():
    parser = argparse.ArgumentParser(description="ML 模型训练")
    parser.add_argument("--start", default="2022-01-01")
    parser.add_argument("--end", default="2024-12-31")
    parser.add_argument("--export", action="store_true", help="导出训练数据")
    parser.add_argument("--train", action="store_true", help="训练模型")
    parser.add_argument("--data", default="output/training/features.csv", help="特征文件路径")
    parser.add_argument("--model-output", default="output/models/xgb_scorer.pkl")
    args = parser.parse_args()

    config = load_strategy_config("zhixing")
    data_repo = get_repo(get_db_path())

    if args.export:
        export_training_data(args.start, args.end, config, data_repo, args.data)

    if args.train:
        train_xgboost(args.data, args.model_output)


if __name__ == "__main__":
    main()
