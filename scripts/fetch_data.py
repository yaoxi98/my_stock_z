#!/usr/bin/env python3
"""数据获取入口：增量更新历史K线 + 复权因子"""
import argparse
import sys
from pathlib import Path

# Add project root to path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from stockz.data.fetcher import TushareFetcher
from stockz.data.storage import Storage
from stockz.data.calendar import get_latest_trading_day
from stockz.utils.config import load_config, get_db_path
from stockz.utils.logger import get_logger

logger = get_logger(__name__)


def main():
    parser = argparse.ArgumentParser(description="股票数据获取")
    parser.add_argument("--codes", nargs="*", help="股票代码列表（空=使用已有股票列表）")
    parser.add_argument("--start", help="起始日期 YYYY-MM-DD")
    parser.add_argument("--end", default=None, help="结束日期（默认今天）")
    parser.add_argument("--adj-factor", action="store_true", help="同步更新复权因子")
    parser.add_argument("--all", action="store_true", help="更新所有已有股票")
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


if __name__ == "__main__":
    main()
