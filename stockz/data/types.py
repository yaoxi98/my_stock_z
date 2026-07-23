"""数据层列名常量"""

# stock_history 表列
COL_DATE = "date"
COL_CODE = "code"
COL_OPEN = "open"
COL_HIGH = "high"
COL_LOW = "low"
COL_CLOSE = "close"
COL_VOLUME = "volume"
COL_AMOUNT = "amount"
COL_PCT_CHANGE = "pct_change"
COL_TURNOVER = "turnover"

# adj_factor 表列
COL_ADJ_FACTOR = "adj_factor"

# OHLC 列（用于前复权调整）
OHLC_COLS = [COL_OPEN, COL_HIGH, COL_LOW, COL_CLOSE]

# stock_history 完整列顺序
HISTORY_COLS = [
    COL_DATE, COL_CODE, COL_OPEN, COL_HIGH, COL_LOW, COL_CLOSE,
    COL_VOLUME, COL_AMOUNT, COL_PCT_CHANGE, COL_TURNOVER,
]
