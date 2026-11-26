#!/usr/bin/env python3
"""每日收盘后增量更新行情数据（cron 入口）

一次运行做四件事：
  1. 取「最近交易日」作为目标日（本地日历，config/holidays.json）
  2. 从 stock_history / adj_factor / index_history 三张表的进度里取最早的一个，
     逐日增量补齐（任一张表落后都会被补上，写库是幂等 upsert，重跑安全）
  3. 校验目标日的日线、复权因子、指数是否齐备；换手率缺失时用 daily_basic 回填
  4. 数据源当天数据还没发布时，按 --interval 等待重试，最多 --attempts 次

用法:
    python scripts/daily_update.py                     # 默认 3 次尝试，间隔 20 分钟
    python scripts/daily_update.py --attempts 1 --interval 0   # 只跑一次（手动补数据）
    python scripts/daily_update.py --index-code 000905.SH      # 换指数

cron 示例（工作日 18:00）:
    0 18 * * 1-5 cd /home/ubuntu/stock && .venv/bin/python scripts/daily_update.py \
        >> output/logs/daily_update.log 2>&1

退出码: 0=数据已最新（或当日非交易日） 1=重试后仍未补齐
"""

from __future__ import annotations

import argparse
import fcntl
import sqlite3
import subprocess
import sys
import time
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from stockz.data.calendar import get_latest_trading_day  # noqa: E402
from stockz.data.fetcher import TushareFetcher  # noqa: E402
from stockz.utils.config import get_db_path, load_config  # noqa: E402
from stockz.utils.logger import get_logger  # noqa: E402

logger = get_logger(__name__)

TABLES = ("stock_history", "adj_factor", "index_history")
LOCK_PATH = PROJECT_ROOT / "output" / "logs" / ".daily_update.lock"
# 换手率缺失比例超过该阈值才回填，避免个别停牌股触发无谓请求
TURNOVER_GAP_RATIO = 0.005


def table_latest(conn: sqlite3.Connection, table: str) -> str | None:
    """某张表里的最大交易日（表为空或不存在时返回 None）"""
    try:
        row = conn.execute(f"SELECT MAX(date) FROM {table}").fetchone()
    except sqlite3.OperationalError:
        return None
    return row[0] if row else None


def next_start(conn: sqlite3.Connection) -> str | None:
    """下一次增量更新的起点：三张表中最早进度日的次日"""
    latest = [d for d in (table_latest(conn, t) for t in TABLES) if d]
    if not latest:
        return None
    return (datetime.strptime(min(latest), "%Y-%m-%d") + timedelta(days=1)).strftime("%Y-%m-%d")


def turnover_nulls(conn: sqlite3.Connection, date: str) -> tuple[int, int]:
    """某日换手率缺失行数与总行数"""
    row = conn.execute(
        "SELECT COUNT(*), COALESCE(SUM(turnover IS NULL), 0) FROM stock_history WHERE date=?",
        (date,),
    ).fetchone()
    return int(row[1]), int(row[0])


def run_step(script: str, extra_args: list[str]) -> bool:
    """跑一个 scripts/ 下的子命令，输出逐行转进日志"""
    cmd = [sys.executable, str(PROJECT_ROOT / "scripts" / script), *extra_args]
    logger.info("执行: %s", " ".join(cmd[1:]))
    proc = subprocess.Popen(
        cmd,
        cwd=str(PROJECT_ROOT),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
    )
    assert proc.stdout is not None
    for line in proc.stdout:
        line = line.rstrip()
        if line:
            logger.info("  %s", line)
    return proc.wait() == 0


def is_trading_day_remote(fetcher: TushareFetcher, date: str) -> bool:
    """用数据源确认某天是否交易日（用于兜底本地节假日表缺失/过期的情况）"""
    try:
        return bool(fetcher.fetch_trade_cal(date, date))
    except Exception as e:  # 网络/限频时不阻断主流程
        logger.warning("查询交易日历失败（%s），跳过该兜底判断", e)
        return True


def verify(conn: sqlite3.Connection, target: str) -> list[str]:
    """检查目标日各表是否齐备，返回问题列表"""
    problems = []
    for table in TABLES:
        got = table_latest(conn, table)
        if not got or got < target:
            problems.append(f"{table} 最新 {got or '空'} < 目标 {target}")
    nulls, total = turnover_nulls(conn, target)
    if total and nulls / total > TURNOVER_GAP_RATIO:
        problems.append(f"{target} 换手率缺失 {nulls}/{total}")
    return problems


@contextmanager
def single_instance_lock():
    """进程级单实例锁，yield 是否抢到锁（拿不到说明上一轮还在跑）"""
    LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(LOCK_PATH, "w") as fh:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
            return
        try:
            yield True
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


def update(token: str, target: str, args: argparse.Namespace) -> int:
    """按目标交易日补齐数据，返回退出码"""
    db_path = get_db_path()
    fetcher = TushareFetcher(token=token)
    logger.info("===== 每日数据更新开始，目标交易日 %s =====", target)
    index_args = ["--index-code", args.index_code] if args.index_code else []

    for attempt in range(1, args.attempts + 1):
        logger.info("----- 第 %d/%d 次尝试 -----", attempt, args.attempts)
        conn = sqlite3.connect(db_path)
        try:
            start = next_start(conn)
        finally:
            conn.close()

        if start is None:
            logger.error("数据库中还没有任何行情数据，请先执行首次全量拉取（fetch_data.py --all）")
            return 1

        if start <= target:
            ok = run_step("fetch_data.py", ["--by-date", "--start", start, *index_args])
            if not ok:
                logger.warning("fetch_data.py 非 0 退出，继续校验数据完整性")
        else:
            logger.info("库内进度已超过目标日（%s > %s），无需拉取", start, target)

        conn = sqlite3.connect(db_path)
        try:
            problems = verify(conn, target)
        finally:
            conn.close()

        if problems:
            logger.warning("校验未通过: %s", "；".join(problems))
            # 换手率单独缺时，用 daily_basic 回填
            if any("换手率" in p for p in problems):
                run_step("fetch_turnover.py", ["--start", target, "--end", target])
                conn = sqlite3.connect(db_path)
                try:
                    problems = verify(conn, target)
                finally:
                    conn.close()

        if not problems:
            logger.info("===== 更新完成，数据已到 %s =====", target)
            return 0

        # 目标日可能其实不是交易日（节假日表过期）：向数据源确认后放行
        if not is_trading_day_remote(fetcher, target):
            logger.info(
                "%s 数据源判定为非交易日，本次视为完成（建议更新 config/holidays.json）", target
            )
            return 0

        if attempt < args.attempts:
            logger.info("数据源可能尚未发布 %s，%d 秒后重试", target, args.interval)
            time.sleep(args.interval)

    logger.error("===== 重试 %d 次后仍未补齐到 %s =====", args.attempts, target)
    return 1


def main() -> int:
    parser = argparse.ArgumentParser(description="每日收盘后增量更新行情数据")
    parser.add_argument("--attempts", type=int, default=3, help="最大尝试次数，默认 3")
    parser.add_argument("--interval", type=int, default=1200, help="重试间隔秒数，默认 1200")
    parser.add_argument("--index-code", default=None, help="同时更新的指数代码，默认沿用 000300.SH")
    args = parser.parse_args()

    config = load_config()
    token = config.get("tushare", {}).get("token", "")
    if not token or token.startswith("$"):
        logger.error("未配置 tushare token（config/settings.yaml 或 TUSHARE_TOKEN）")
        return 1

    with single_instance_lock() as acquired:
        if not acquired:
            logger.warning("上一轮更新仍在运行，本次跳过")
            return 0
        return update(token, get_latest_trading_day(), args)


if __name__ == "__main__":
    sys.exit(main())
