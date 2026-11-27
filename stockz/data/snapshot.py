"""盘中行情快照（腾讯财经批量行情接口）

用途：Tushare 的日线要收盘后 15:00–16:00 才入库，尾盘（14:40 之后）选股时库里
还没有当天的 K 线。这里用腾讯财经的批量行情接口拿到全市场最新价、开高低、
成交量额、换手率，字段口径与 tushare daily / daily_basic 对齐：

    成交量：手      （与 stock_history.volume 一致）
    成交额：万元 → 千元（×10，与 stock_history.amount 一致）
    涨跌幅、换手率：%（与 stock_history.pct_change / turnover 一致）

接口特点：一个请求可带数百个代码，全市场约 10 个请求、1～2 秒返回；停牌股最新价
为 0，会被剔除。拿到的是「未完成的当日 K 线」，盘中会持续变化，只适合尾盘预判，
不要当作最终收盘数据入库。

字段位置（腾讯 v_<code>="..."，按 ~ 分割）：
    1 名称  3 最新价  4 昨收  5 今开  6 成交量(手)
    30 时间 32 涨跌幅  33 最高  34 最低  37 成交额(万元)  38 换手率
"""
from concurrent.futures import ThreadPoolExecutor

import pandas as pd
import requests

_URL = "https://qt.gtimg.cn/q="
_HEADERS = {"User-Agent": "Mozilla/5.0", "Referer": "https://gu.qq.com/"}
_BATCH_SIZE = 400
_TIMEOUT = 10

# 腾讯行情字段下标
_F_NAME, _F_PRICE, _F_PREV_CLOSE, _F_OPEN = 1, 3, 4, 5
_F_VOLUME, _F_PCT_CHANGE, _F_HIGH, _F_LOW = 6, 32, 33, 34
_F_AMOUNT, _F_TURNOVER = 37, 38
_MIN_FIELDS = 39


def _to_quote_code(code: str) -> str:
    """000001.SZ -> sz000001；600000.SH -> sh600000；920067.BJ -> bj920067"""
    pure, _, market = code.partition(".")
    return market.lower() + pure


def _parse_lines(text: str) -> list[dict]:
    rows = []
    for line in text.strip().split("\n"):
        if '="' not in line:
            continue
        body = line.split('="', 1)[1].rstrip('";')
        f = body.split("~")
        if len(f) < _MIN_FIELDS:
            continue
        rows.append(
            {
                "code": f[2],
                "name": f[_F_NAME],
                "close": f[_F_PRICE],
                "pre_close": f[_F_PREV_CLOSE],
                "open": f[_F_OPEN],
                "high": f[_F_HIGH],
                "low": f[_F_LOW],
                "volume": f[_F_VOLUME],
                "amount": f[_F_AMOUNT],
                "pct_change": f[_F_PCT_CHANGE],
                "turnover": f[_F_TURNOVER],
            }
        )
    return rows


def _fetch_batch(quote_codes: str) -> list[dict]:
    resp = requests.get(_URL + quote_codes, headers=_HEADERS, timeout=_TIMEOUT)
    resp.raise_for_status()
    resp.encoding = "gbk"
    return _parse_lines(resp.text)


def fetch_market_snapshot(
    codes: list[str], date: str | None = None, batch_size: int = _BATCH_SIZE, workers: int = 4
) -> pd.DataFrame:
    """拉一批股票的最新行情快照

    Args:
        codes: 股票代码列表（带市场后缀，如 000001.SZ）
        date: 快照日期标记，默认今天
        batch_size: 每个请求带多少个代码
        workers: 并发请求数

    Returns:
        DataFrame，columns = [date, code, open, high, low, close, volume,
        amount, pct_change, turnover]，与 stock_history 同构；停牌（最新价≤0）已剔除
    """
    if not codes:
        return pd.DataFrame()

    batches = [
        ",".join(_to_quote_code(c) for c in codes[i : i + batch_size])
        for i in range(0, len(codes), batch_size)
    ]
    rows: list[dict] = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for part in pool.map(_fetch_batch, batches):
            rows.extend(part)

    return rows_to_frame(rows, date)


def rows_to_frame(rows: list[dict], date: str | None = None) -> pd.DataFrame:
    """把解析出的原始行情行规整成 stock_history 口径（单位换算 + 代码补后缀 + 去停牌）"""
    if not rows:
        return pd.DataFrame()

    df = pd.DataFrame(rows)
    for col in ("open", "high", "low", "close", "volume", "amount", "pct_change", "turnover"):
        df[col] = pd.to_numeric(df[col], errors="coerce").astype(float)

    df = df[df["close"].fillna(0) > 0].copy()
    df["code"] = df["code"].astype(str).map(_with_suffix)
    # 科创板（688/689）腾讯返回的成交量单位是「股」，其余板块是「手」
    star = df["code"].str.startswith(("688", "689"))
    df.loc[star, "volume"] = df.loc[star, "volume"] / 100.0
    df["date"] = pd.Timestamp(date or pd.Timestamp.now()).strftime("%Y-%m-%d")
    df["amount"] = df["amount"] * 10.0  # 万元 → 千元

    return df[
        [
            "date", "code", "open", "high", "low", "close", "volume", "amount",
            "pct_change", "turnover",
        ]
    ].reset_index(drop=True)


def _with_suffix(pure_code: str) -> str:
    """6 位代码补市场后缀（与股票池里的代码风格一致）"""
    from stockz.data.calendar import format_stock_code

    return format_stock_code(pure_code)


def fetch_index_snapshot(index_code: str = "000300.SH") -> pd.DataFrame:
    """拉单个指数的最新行情（默认沪深300），用于盘中算市场择时

    Returns:
        DataFrame，columns = [date, code, close, volume]（与 index_history 同构）；
        取不到时返回空表
    """
    try:
        rows = _fetch_batch(_to_quote_code(index_code))
    except Exception:
        return pd.DataFrame()
    if not rows:
        return pd.DataFrame()
    row = rows[0]
    close = pd.to_numeric(row["close"], errors="coerce")
    if pd.isna(close) or close <= 0:
        return pd.DataFrame()
    return pd.DataFrame(
        [
            {
                "date": pd.Timestamp.now().strftime("%Y-%m-%d"),
                "code": index_code,
                "close": float(close),
                "volume": pd.to_numeric(row["volume"], errors="coerce"),
            }
        ]
    )
