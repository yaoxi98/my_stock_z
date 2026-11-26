#!/usr/bin/env python3
"""数据获取入口：增量更新历史K线 + 复权因子

两种模式：
    --codes/--all    逐股票增量（首次全量入库用）
    --by-date        按交易日增量（日常更新用，1~3 次调用/天，不受逐股限频影响）
"""
import argparse
import sys
from pathlib import Path

# Add project root to path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pandas as pd

from stockz.data.calendar import get_latest_trading_day
from stockz.data.fetcher import TushareFetcher
from stockz.data.storage import Storage
from stockz.utils.config import get_db_path, load_config
from stockz.utils.logger import get_logger

logger = get_logger(__name__)


def main():
    parser = argparse.ArgumentParser(description="股票数据获取")
    parser.add_argument("--codes", nargs="*", help="股票代码列表（空=使用已有股票列表）")
    parser.add_argument("--start", help="起始日期 YYYY-MM-DD")
    parser.add_argument("--end", default=None, help="结束日期（默认今天）")
    parser.add_argument("--adj-factor", action="store_true", help="同步更新复权因子")
    parser.add_argument("--all", action="store_true", help="更新所有已有股票")
    parser.add_argument("--by-date", action="store_true",
                        help="按交易日增量更新全市场（推荐日常使用）")
    parser.add_argument("--index-code", default="000300.SH", help="同时更新的指数代码")
    parser.add_argument("--stock-list", action="store_true",
                        help="刷新 stock_basic（ST 过滤依赖此表）")
    args = parser.parse_args()

    config = load_config()
    token = config.get("tushare", {}).get("token", "")
    if not token or token.startswith("$"):
        logger.error("请设置 TUSHARE_TOKEN 环境变量或在 config/settings.yaml 中配置")
        sys.exit(1)

    db_path = get_db_path()
    fetcher = TushareFetcher(token=token)
    storage = Storage(db_path=db_path)

    end_date = args.end or get_latest_trading_day()

    if args.stock_list:
        refresh_stock_list(fetcher, storage)
        return

    if args.by_date:
        update_by_date(fetcher, storage, args.start, end_date, args.index_code)
        return

    if args.codes:
        codes = args.codes
    elif args.all:
        codes = storage.list_codes()
        if not codes:
            logger.error("数据库中无股票记录，请用 --codes 指定代码")
            sys.exit(1)
    else:
        parser.print_help()
        sys.exit(0)

    logger.info(f"更新 {len(codes)} 只股票，截止 {end_date}")
    for i, code in enumerate(codes):
        try:
            start = args.start or storage.get_latest_date(code) or "2020-01-01"
            df = fetcher.fetch_daily(code, start, end_date)
            if not df.empty:
                storage.save_daily(df)
            if args.adj_factor:
                adj_df = fetcher.fetch_adj_factor(code, start, end_date)
                if not adj_df.empty:
                    storage.save_adj_factor(adj_df)
            if (i + 1) % 50 == 0:
                logger.info(f"  进度: {i+1}/{len(codes)}")
        except Exception as e:
            logger.warning(f"{code}: {e}")


def refresh_stock_list(fetcher, storage):
    """刷新 stock_basic（code/name/industry/list_date）"""
    df = fetcher.fetch_stock_list()
    if df is None or df.empty:
        logger.error("获取股票列表失败，stock_basic 未更新")
        return
    rows = storage.save_stock_list(df)
    st_count = int(df["name"].str.contains("ST", na=False).sum()) if "name" in df else 0
    logger.info(f"stock_basic 已更新: {rows} 只（其中 ST/*ST {st_count} 只）")


def update_by_date(fetcher, storage, start, end_date, index_code):
    """按交易日增量更新：全市场日线 + 复权因子 + 指数"""
    import sqlite3

    if start is None:
        conn = sqlite3.connect(storage._db_path)
        try:
            row = conn.execute("SELECT MAX(date) FROM stock_history").fetchone()
        finally:
            conn.close()
        if not row or not row[0]:
            logger.error("数据库中还没有数据，请先用 --codes/--all 做首次全量拉取")
            sys.exit(1)
        start = (pd.Timestamp(row[0]) + pd.Timedelta(days=1)).strftime("%Y-%m-%d")

    # stock_basic 为空时顺手补一次（ST 过滤依赖它）
    import sqlite3 as _sqlite3
    conn = _sqlite3.connect(storage._db_path)
    try:
        n_basic = conn.execute("SELECT COUNT(*) FROM stock_basic").fetchone()[0]
    except _sqlite3.OperationalError:
        n_basic = 0
    finally:
        conn.close()
    if n_basic == 0:
        refresh_stock_list(fetcher, storage)

    dates = fetcher.fetch_trade_cal(start, end_date)
    logger.info(f"按交易日增量更新: {start} ~ {end_date}，共 {len(dates)} 个交易日")
    total_rows = 0
    for d in dates:
        daily = fetcher.fetch_daily_by_date(d)
        if daily.empty:
            logger.warning(f"{d}: 无日线数据（可能尚未收盘/未发布），跳过")
            continue
        rows = storage.save_daily(daily)
        # 换手率在 daily_basic 里，daily 接口没有这个字段
        storage.update_turnover(fetcher.fetch_daily_basic(d))
        storage.save_adj_factor(fetcher.fetch_adj_factor_by_date(d))
        storage.save_index_daily(fetcher.fetch_index_daily_by_date(index_code, d))
        total_rows += rows
        logger.info(f"{d}: 写入 {rows} 只股票")
    logger.info(f"完成: 累计写入 {total_rows} 行")


if __name__ == "__main__":
    main()
