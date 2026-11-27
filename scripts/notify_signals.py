#!/usr/bin/env python3
"""把某日的知行选股结果发到飞书群（Webhook 自定义机器人）

流程：读信号 CSV → 补名称/行业/价格/成交额 → 附大盘择时结论 → 发飞书

用法:
    python scripts/notify_signals.py --dry-run          # 只打印消息，不发
    python scripts/notify_signals.py                    # 发到 config/settings.yaml 里的 webhook
    python scripts/notify_signals.py --date 2026-11-26 --webhook https://open.feishu.cn/...
    FEISHU_WEBHOOK=https://... python scripts/notify_signals.py   # 用环境变量覆盖

webhook 配置优先级: --webhook > 环境变量 FEISHU_WEBHOOK > config/settings.yaml 的 notify.feishu_webhook
若机器人开了「加签」，还需配置 notify.feishu_secret（或 --secret / 环境变量 FEISHU_SECRET）
"""
import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pandas as pd

from stockz.data.api import get_repo
from stockz.research.notifier import FeishuError, FeishuNotifier
from stockz.research.report import build_signal_report, enrich_signals
from stockz.strategy.zhixing import ZhixingScanner
from stockz.utils.config import get_db_path, load_config, load_strategy_config
from stockz.utils.logger import get_logger

logger = get_logger(__name__)

DEFAULT_TOP = 10


def load_signals(path: Path) -> pd.DataFrame:
    if not path.exists():
        raise FileNotFoundError(
            f"信号文件不存在: {path}\n"
            f"先跑扫描: python scripts/run_zhixing.py --scan-only --start <date> --end <date>"
        )
    return pd.read_csv(path)


def resolve_webhook(args, config: dict) -> tuple[str | None, str | None]:
    """webhook/secret 优先级：命令行 > 环境变量 > 配置文件"""
    notify_cfg = config.get("notify") or {}
    webhook = args.webhook or os.getenv("FEISHU_WEBHOOK") or notify_cfg.get("feishu_webhook")
    secret = args.secret or os.getenv("FEISHU_SECRET") or notify_cfg.get("feishu_secret")
    return webhook, secret


def main() -> int:
    parser = argparse.ArgumentParser(description="知行选股结果推送到飞书")
    parser.add_argument("--date", default=None, help="交易日 YYYY-MM-DD，默认今天")
    parser.add_argument(
        "--signals", default=None, help="信号 CSV 路径，默认 output/signals/zhixing_<date>_<date>.csv"
    )
    parser.add_argument("--top", type=int, default=DEFAULT_TOP, help="推送前 N 只，默认 10")
    parser.add_argument("--webhook", default=None, help="飞书 webhook，默认读配置/环境变量")
    parser.add_argument("--secret", default=None, help="飞书加签 secret（机器人开了加签才需要）")
    parser.add_argument("--dry-run", action="store_true", help="只打印消息不发送")
    args = parser.parse_args()

    config = load_config()
    date = args.date or pd.Timestamp.now().strftime("%Y-%m-%d")
    signals_path = Path(
        args.signals
        or f"output/signals/zhixing_{date.replace('-', '')}_{date.replace('-', '')}.csv"
    )

    try:
        signals = load_signals(signals_path)
    except FileNotFoundError as e:
        logger.error(str(e))
        return 1

    df = enrich_signals(signals, date)
    scanner = ZhixingScanner(load_strategy_config("zhixing"))
    timing = scanner.market_timing(get_repo(get_db_path()), date)
    report = build_signal_report(df, date, timing, top=args.top)

    if args.dry_run:
        print(report)
        return 0

    webhook, secret = resolve_webhook(args, config)
    if not webhook:
        logger.error(
            "未配置 webhook：加 --webhook，或设置环境变量 FEISHU_WEBHOOK，"
            "或在 config/settings.yaml 写 notify.feishu_webhook"
        )
        return 1

    try:
        FeishuNotifier(webhook, secret=secret).send_text(report)
    except FeishuError as e:
        logger.error("发送失败: %s", e)
        return 1
    logger.info("已推送到飞书群（%s 只）", min(len(df), args.top))
    return 0


if __name__ == "__main__":
    sys.exit(main())
