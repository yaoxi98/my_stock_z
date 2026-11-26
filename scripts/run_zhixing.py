#!/usr/bin/env python3
"""知行策略：扫描 + 回测"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pandas as pd

from stockz.backtest import BacktestEngine
from stockz.backtest.executors import SwingExecutor
from stockz.data.api import get_repo
from stockz.research.experiment import ExperimentTracker
from stockz.strategy.zhixing import ZhixingScanner
from stockz.utils.config import get_db_path, load_backtest_config, load_strategy_config
from stockz.utils.logger import get_logger

logger = get_logger(__name__)


def main():
    parser = argparse.ArgumentParser(description="知行砖形图策略")
    parser.add_argument("--start", default="2024-01-01", help="起始日期")
    parser.add_argument("--end", default="2025-12-31", help="结束日期")
    parser.add_argument("--scan-only", action="store_true", help="仅扫描信号")
    parser.add_argument("--bt-only", action="store_true", help="仅回测（需 --signals）")
    parser.add_argument("--signals", help="已有信号 CSV 路径")
    parser.add_argument("--stop-loss", type=float, default=None, help="覆盖止损百分比")
    parser.add_argument("--max-positions", type=int, default=None, help="覆盖最大仓位数")
    parser.add_argument("--optimize", action="store_true", help="参数优化模式")
    parser.add_argument("--tag", default=None, help="实验标签")
    parser.add_argument("--no-record", action="store_true", help="跳过实验记录")
    args = parser.parse_args()

    config = load_strategy_config("zhixing")
    data_repo = get_repo(get_db_path())

    # Scan
    if args.bt_only:
        if not args.signals:
            logger.error("--bt-only 需要配合 --signals 使用")
            sys.exit(1)
        signals = pd.read_csv(args.signals)
    else:
        scanner = ZhixingScanner(config)
        signals = scanner.scan(args.start, args.end, data_repo)
        if signals.empty:
            logger.error("未生成任何信号")
            sys.exit(1)
        # Save signals
        output_dir = Path("output/signals")
        output_dir.mkdir(parents=True, exist_ok=True)
        sig_path = output_dir / f"zhixing_{args.start.replace('-','')}_{args.end.replace('-','')}.csv"
        signals.to_csv(sig_path, index=False)
        logger.info(f"信号已保存: {sig_path} ({len(signals)} 条)")

    if args.scan_only:
        return

    # Backtest
    bt_config = load_backtest_config()
    engine = BacktestEngine(bt_config)

    # Only pass params that SwingExecutor actually accepts
    executor_cfg = config.get("executor", {})
    executor_params = {}
    valid_keys = ["stop_loss_pct", "intraday_stop_loss", "timeout_days",
                  "day3_not_up_exit", "max_positions", "lot_size", "min_score"]
    for k in valid_keys:
        if k in executor_cfg:
            executor_params[k] = executor_cfg[k]

    # market_timing.enabled 决定回测时是否按指数趋势过滤买入
    timing_cfg = config.get("market_timing") or {}
    if "enabled" in timing_cfg:
        executor_params["index_timing"] = bool(timing_cfg["enabled"])

    if args.stop_loss is not None:
        executor_params["stop_loss_pct"] = args.stop_loss
    if args.max_positions is not None:
        executor_params["max_positions"] = args.max_positions

    result = engine.run(
        signals, data_repo,
        executor_cls=SwingExecutor,
        start=args.start, end=args.end,
        use_coc=True,
        **executor_params,
    )
    result.generate_report(title="知行砖形图策略")
    print(result.summary())

    # Experiment tracking
    if not args.no_record:
        tracker = ExperimentTracker("zhixing")
        with tracker.new_run(config, tag=args.tag) as run:
            run.save_result(result)
            run.save_signals(signals)
            logger.info(f"实验已记录: {run.version}")


if __name__ == "__main__":
    main()