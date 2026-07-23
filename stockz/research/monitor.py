"""线上实时监控"""
import logging
from datetime import datetime

import pandas as pd

from stockz.data.repo import DataRepo
from stockz.data.calendar import is_trading_day
from stockz.strategy.base import BaseScanner
from stockz.research.notifier import Notifier

logger = logging.getLogger(__name__)


class RealtimeMonitor:
    """实时监控：定时扫描 + 推送通知"""

    def __init__(self, scanner: BaseScanner, data_repo: DataRepo,
                 notifiers: list[Notifier] = None):
        self.scanner = scanner
        self.data_repo = data_repo
        self.notifiers = notifiers or []

    def run_daily(self, top_n: int = 10) -> pd.DataFrame:
        """执行当日扫描 + 发送通知"""
        today = datetime.now()
        if not is_trading_day(today):
            logger.info("今日非交易日，跳过扫描")
            return pd.DataFrame()

        date_str = today.strftime("%Y-%m-%d")
        # Scan recent period to get today's signals
        from stockz.data.calendar import get_latest_trading_day
        end_date = get_latest_trading_day(today)

        # Use 5 trading days window for signal scanning
        start_date = (today - pd.Timedelta(days=10)).strftime("%Y-%m-%d")

        logger.info(f"实时扫描: {start_date} ~ {end_date}")
        signals = self.scanner.scan(start_date, end_date, self.data_repo)

        if signals.empty:
            logger.info("今日无信号")
            return signals

        # Filter to today only
        today_signals = signals[signals["date"] == end_date]
        if today_signals.empty:
            logger.info(f"今日({end_date})无信号")
            return today_signals

        # Top N
        today_signals = today_signals.nlargest(top_n, "score")
        logger.info(f"今日信号: {len(today_signals)} 只")

        # Notify
        title = f"知行信号 {end_date}"
        for notifier in self.notifiers:
            try:
                notifier.send(today_signals, title=title)
            except Exception as e:
                logger.error(f"通知发送失败: {e}")

        return today_signals
