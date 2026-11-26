#!/usr/bin/env python3
"""换手率回填：按交易日拉 tushare daily_basic 的 turnover_rate 写入 stock_history.turnover

tushare 的 daily 接口不含换手率，需要 daily_basic 单独取。

用法:
    python scripts/fetch_turnover.py                      # 回填全部分缺失日期
    python scripts/fetch_turnover.py --start 2024-01-01 --end 2025-06-30
    python scripts/fetch_turnover.py --force              # 已有 turnover 的日期也重拉
"""
import argparse
import sqlite3
import sys
import time
from pathlib import Path

import pandas as pd

# Add project root to path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from stockz.data.fetcher import TushareFetcher
from stockz.data.storage import Storage
from stockz.utils.config import get_db_path, load_config
from stockz.utils.logger import get_logger

logger = get_logger(__name__)


def main():
    parser = argparse.ArgumentParser(description="换手率回填")
    parser.add_argument("--start", default=None, help="起始日期 YYYY-MM-DD")
    parser.add_argument("--end", default=None, help="结束日期 YYYY-MM-DD")
    parser.add_argument("--force", action="store_true", help="已有换手率的日期也重拉")
    parser.add_argument("--interval", type=float, default=0.35, help="请求间隔秒")
    parser.add_argument("--batch-size", type=int, default=20, help="每多少个交易日提交一次写库")
    args = parser.parse_args()

    config = load_config()
    token = config.get("tushare", {}).get("token", "")
    if not token or token.startswith("$"):
        logger.error("请设置 TUSHARE_TOKEN 环境变量或在 config/settings.yaml 中配置")
        sys.exit(1)

    db_path = get_db_path()
    fetcher = TushareFetcher(token=token)
    fetcher._call_interval = args.interval
    storage = Storage(db_path=db_path)

    conn = sqlite3.connect(db_path)
    try:
        sql = "SELECT DISTINCT date FROM stock_history"
        params = []
        cond = []
        if args.start:
            cond.append("date >= ?")
            params.append(args.start)
        if args.end:
            cond.append("date <= ?")
            params.append(args.end)
        if cond:
            sql += " WHERE " + " AND ".join(cond)
        dates = [r[0] for r in conn.execute(sql + " ORDER BY date", params).fetchall()]

        if not args.force:
            filled = {
                r[0] for r in conn.execute(
                    "SELECT date FROM stock_history WHERE turnover IS NOT NULL GROUP BY date"
                ).fetchall()
            }
            dates = [d for d in dates if d not in filled]
    finally:
        conn.close()

    logger.info(f"待回填 {len(dates)} 个交易日")
    t0 = time.time()
    total = 0
    failed = 0
    buf: list[pd.DataFrame] = []

    def flush() -> None:
        nonlocal total, buf
        if not buf:
            return
        total += storage.update_turnover(pd.concat(buf, ignore_index=True))
        buf = []

    for i, d in enumerate(dates, 1):
        try:
            buf.append(fetcher.fetch_daily_basic(d))
            if len(buf) >= args.batch_size:
                flush()
        except Exception as e:
            failed += 1
            logger.warning(f"{d}: {e}")
        if i % 100 == 0 or i == len(dates):
            flush()
            el = time.time() - t0
            logger.info(f"进度 {i}/{len(dates)} 更新 {total} 行 失败 {failed} 用时 {el/60:.1f}min")

    logger.info(f"完成: 更新 {total} 行, 失败 {failed} 个交易日, 用时 {(time.time()-t0)/60:.1f} 分钟")


if __name__ == "__main__":
    main()
