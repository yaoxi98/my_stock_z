"""backtrader 数据源适配"""
import logging

import backtrader as bt
import pandas as pd

from stockz.data.repo import DataRepo

logger = logging.getLogger(__name__)


class SQLitePandasData(bt.feeds.PandasData):
    """扩展 PandasData，增加 pct_change_raw 线"""
    lines = ("pct_change_raw",)
    params = (
        ("datetime", None),
        ("open", "open"),
        ("high", "high"),
        ("low", "low"),
        ("close", "close"),
        ("volume", "volume"),
        ("openinterest", -1),
        ("pct_change_raw", "pct_change"),
    )


def create_feeds(
    data_repo: DataRepo,
    codes: list[str],
    start_date: str,
    end_date: str,
) -> dict[str, SQLitePandasData]:
    """使用 DataRepo 加载数据并创建 backtrader feeds

    Args:
        data_repo: 数据访问接口
        codes: 股票代码列表
        start_date: 起始日期
        end_date: 结束日期

    Returns:
        {code: SQLitePandasData} 字典
    """
    feeds = {}
    for code in codes:
        df = data_repo.get_history(code, start_date, end_date, adj=True)
        if df.empty:
            continue

        # DataRepo returns df with datetime index
        # Ensure it's proper datetime index for backtrader
        if not isinstance(df.index, pd.DatetimeIndex):
            if "date" in df.columns:
                df["date"] = pd.to_datetime(df["date"])
                df = df.set_index("date")
            else:
                df.index = pd.to_datetime(df.index)

        feed = SQLitePandasData(
            dataname=df,
            fromdate=pd.Timestamp(start_date),
            todate=pd.Timestamp(end_date),
        )
        feeds[code] = feed

    logger.info(f"创建了 {len(feeds)}/{len(codes)} 个数据源")
    return feeds
