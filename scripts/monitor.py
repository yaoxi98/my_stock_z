#!/usr/bin/env python3
"""实时监控入口"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from stockz.data.api import get_repo
from stockz.strategy.zhixing import ZhixingScanner
from stockz.research.monitor import RealtimeMonitor
from stockz.research.notifier import FileNotifier, FeishuNotifier
from stockz.utils.config import load_config, load_strategy_config, get_db_path
from stockz.utils.logger import get_logger

logger = get_logger(__name__)


def main():
    config = load_config()
    strategy_config = load_strategy_config("zhixing")
    data_repo = get_repo(get_db_path())

    scanner = ZhixingScanner(strategy_config)
    notifiers = [FileNotifier("output/signals")]

    # Optional: Feishu webhook
    feishu_url = config.get("notify", {}).get("feishu_webhook")
    if feishu_url:
        notifiers.append(FeishuNotifier(feishu_url))

    monitor = RealtimeMonitor(scanner, data_repo, notifiers)
    signals = monitor.run_daily(top_n=10)
    if not signals.empty:
        print(signals.to_string(index=False))


if __name__ == "__main__":
    main()
