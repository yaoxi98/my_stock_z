#!/usr/bin/env python3
"""尾盘盘中选股（14:40 之后跑，收盘前拿到名单）

为什么需要这个脚本：
    Tushare 的当日日线要 15:00–16:00 才入库，14:40 跑常规扫描时库里还没有今天的
    K 线。这里用腾讯行情快照把当天的 bar 补上（收盘价/开高低/成交量已验证与官方
    日线一致），让指标、硬约束、打分都能算到今天。

流程：
    1. 取昨日及以前的历史行情（前复权） + 今日快照 → 拼成完整行情
    2. 计算指标 → 股票池过滤 → 7 条硬约束 → 软约束打分 → 取 top N
    3. 指数同样拼一根今日快照，算出大盘择时
    4. 结果存 CSV 并推送飞书

用法:
    python scripts/scan_intraday.py --dry-run     # 只打印，不发送
    python scripts/scan_intraday.py               # 扫描 + 推送飞书
    python scripts/scan_intraday.py --date 2026-11-26 --no-notify

注意：盘中拿到的是「未完成的当日 K 线」，14:40 到收盘还有 20 分钟，砖形图/量能/
上影线等指标仍会变化，信号可能出现漂移；收盘后应以 run_zhixing.py + 官方数据复核。
"""
import argparse
import sys
from datetime import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pandas as pd

from stockz.data.api import get_repo
from stockz.data.calendar import is_trading_day
from stockz.data.snapshot import fetch_index_snapshot, fetch_market_snapshot
from stockz.research.notifier import FeishuError, FeishuNotifier
from stockz.research.report import build_signal_report, enrich_with_quotes
from stockz.strategy.zhixing import ZhixingScanner
from stockz.strategy.zhixing.scanner import compute_index_features
from stockz.utils.config import get_db_path, load_config, load_strategy_config
from stockz.utils.logger import get_logger

logger = get_logger(__name__)


def market_phase(now: pd.Timestamp) -> str:
    """当前处于交易日的哪个阶段（决定快照是不是「未完成 K 线」）"""
    t = now.time()
    if t < time(9, 30):
        return "未开盘，快照为昨收"
    if t < time(11, 30):
        return "交易中"
    if t < time(13, 0):
        return "午间休市"
    if t < time(15, 0):
        return "交易中"
    return "已收盘，收盘价已确定"


def resolve_webhook(args, config: dict):
    notify_cfg = config.get("notify") or {}
    import os

    webhook = args.webhook or os.getenv("FEISHU_WEBHOOK") or notify_cfg.get("feishu_webhook")
    secret = args.secret or os.getenv("FEISHU_SECRET") or notify_cfg.get("feishu_secret")
    return webhook, secret


def build_market(repo, scanner: ZhixingScanner, date: str):
    """昨日及以前的历史行情 + 今日盘中快照"""
    lookback = scanner.scanner_cfg.get("lookback_days", 120)
    start = (pd.Timestamp(date) - pd.Timedelta(days=lookback)).strftime("%Y-%m-%d")

    hist = repo.get_market_history(None, start, date)
    if hist.empty:
        raise RuntimeError("历史行情为空，先跑 scripts/daily_update.py 补数据")
    if "date" not in hist.columns:
        hist = hist.reset_index()
    hist["date"] = pd.to_datetime(hist["date"])
    today_ts = pd.Timestamp(date)
    hist = hist[hist["date"] < today_ts]

    # 只用近 10 个交易日内出现过的代码，减少无谓请求
    recent = hist[hist["date"] >= today_ts - pd.Timedelta(days=15)]
    codes = sorted(recent["code"].unique().tolist())
    snap = fetch_market_snapshot(codes, date=date)
    if snap.empty:
        raise RuntimeError("行情快照为空，检查网络或接口是否可用")
    snap["date"] = pd.to_datetime(snap["date"])
    logger.info("历史 %d 行 + 快照 %d 行 → 拼接计算指标", len(hist), len(snap))

    return pd.concat([hist, snap], ignore_index=True), snap


def build_index_features(repo, scanner: ZhixingScanner, date: str):
    """历史指数 + 今日指数快照 → 指数特征表（含今天的择时值）"""
    idx_df = repo.get_index_history(scanner.index_code, "2000-01-01", "2099-12-31")
    if idx_df.empty:
        logger.warning("index_history 中没有 %s 数据，市场择时无法计算", scanner.index_code)
        return pd.DataFrame(), None
    if idx_df.index.name == "date":
        idx_df = idx_df.reset_index()
    idx_df["date"] = pd.to_datetime(idx_df["date"])
    idx_df = idx_df[idx_df["date"] < pd.Timestamp(date)]

    snap = fetch_index_snapshot(scanner.index_code)
    if not snap.empty:
        snap["date"] = pd.to_datetime(snap["date"])
        idx_df = pd.concat([idx_df, snap], ignore_index=True)

    feats = compute_index_features(
        idx_df,
        ema_period=scanner.trend_cfg.get("ema_period", 10),
        ma_periods=scanner.trend_cfg.get("ma_periods", [14, 28, 57, 114]),
    )
    timing = float(feats.loc[date, "idx_trend_vs_multi"]) if date in feats.index else None
    return feats, timing


def main() -> int:
    parser = argparse.ArgumentParser(description="尾盘盘中选股并推送飞书")
    parser.add_argument("--date", default=None, help="交易日 YYYY-MM-DD，默认今天")
    parser.add_argument("--top", type=int, default=None, help="推送前 N 只，默认取配置 top_n")
    parser.add_argument("--webhook", default=None, help="飞书 webhook，默认读配置/环境变量")
    parser.add_argument("--secret", default=None, help="飞书加签 secret")
    parser.add_argument("--dry-run", action="store_true", help="只打印消息不发送")
    parser.add_argument("--no-notify", action="store_true", help="只算信号并存 CSV，不推送")
    args = parser.parse_args()

    config = load_config()
    date = args.date or pd.Timestamp.now().strftime("%Y-%m-%d")
    today = pd.Timestamp.now().strftime("%Y-%m-%d")
    if date != today:
        logger.error(
            "行情快照只对当天有效（%s ≠ %s）：历史日期请用 "
            "scripts/run_zhixing.py --scan-only --start/--end",
            date,
            today,
        )
        return 1
    if not is_trading_day(pd.Timestamp(date).to_pydatetime()):
        logger.info("%s 非交易日（周末或节假日），跳过", date)
        return 0

    strategy_config = load_strategy_config("zhixing")
    scanner = ZhixingScanner(strategy_config)
    repo = get_repo(get_db_path())
    top = args.top or strategy_config.get("scanner", {}).get("top_n", 10)

    market, snap = build_market(repo, scanner, date)
    indicator = scanner.compute_all_indicators(market)
    del market

    index_features, timing = build_index_features(repo, scanner, date)
    signals = scanner.scan_signals(
        date, date, data_repo=repo, precomputed_df=indicator, index_features=index_features
    )

    out_dir = Path("output/signals")
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = pd.Timestamp.now().strftime("%H%M")
    sig_path = out_dir / f"intraday_{date.replace('-', '')}_{stamp}.csv"
    if not signals.empty:
        signals.to_csv(sig_path, index=False)
        logger.info("盘中信号 %d 条已保存: %s", len(signals), sig_path)

    now = pd.Timestamp.now()
    phase = market_phase(now)
    # 15:00 之后收盘价已定，快照即终值，不必再提示「盘中会变」
    closed = now.time() >= time(15, 0)
    source_note = f"数据源：腾讯行情快照 {now:%H:%M}（{phase}）"
    df = enrich_with_quotes(signals, snap)
    report = build_signal_report(
        df,
        date,
        timing,
        top=top,
        source_note=source_note,
        snapshot=not closed,
    )

    if args.dry_run:
        print(report)
        return 0
    if args.no_notify:
        logger.info("已跳过推送（--no-notify）")
        return 0

    webhook, secret = resolve_webhook(args, config)
    if not webhook:
        logger.error("未配置飞书 webhook，无法推送")
        return 1
    try:
        FeishuNotifier(webhook, secret=secret).send_text(report)
    except FeishuError as e:
        logger.error("推送失败: %s", e)
        return 1
    logger.info("已推送盘中名单到飞书（%s 只）", min(len(df), top))
    return 0


if __name__ == "__main__":
    sys.exit(main())
