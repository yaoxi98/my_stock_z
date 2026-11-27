"""盘中快照解析与单位换算测试（不依赖网络）"""
import pandas as pd

from stockz.data.snapshot import _parse_lines, rows_to_frame


def _row(code: str, close: str, volume: str, amount: str, turnover: str = "1.00") -> dict:
    """按腾讯行情字段位置拼一行原始数据（下标对齐 snapshot.py 里的常量）"""
    fields = [""] * 39
    fields[1] = "测试股"
    fields[2] = code
    fields[3] = close
    fields[4] = "10.00"
    fields[5] = "10.10"
    fields[6] = volume
    fields[32] = "1.35"
    fields[33] = "10.50"
    fields[34] = "9.90"
    fields[37] = amount
    fields[38] = turnover
    return {
        "code": code,
        "name": fields[1],
        "close": close,
        "pre_close": fields[4],
        "open": fields[5],
        "high": fields[33],
        "low": fields[34],
        "volume": volume,
        "amount": amount,
        "pct_change": fields[32],
        "turnover": turnover,
    }


def test_amount_from_wan_to_qian():
    """腾讯成交额是万元，库内是千元：×10"""
    df = rows_to_frame([_row("601766", "6.76", "1647022", "110561")], "2026-11-26")
    assert df.loc[0, "amount"] == 1105610.0


def test_star_volume_in_shares():
    """科创板成交量单位是股，换算成手（÷100）；主板本来就是手"""
    df = rows_to_frame(
        [
            _row("601766", "6.76", "1647022", "110561"),
            _row("688825", "23.10", "264916924", "877998"),
        ],
        "2026-11-26",
    )
    by_code = df.set_index("code")
    assert by_code.loc["601766.SH", "volume"] == 1647022.0
    assert by_code.loc["688825.SH", "volume"] == 2649169.24


def test_suspended_filtered_and_suffix_added():
    df = rows_to_frame(
        [_row("002948", "6.56", "458209", "29953"), _row("000002", "0", "0", "0")],
        "2026-11-26",
    )
    assert df["code"].tolist() == ["002948.SZ"]
    assert df.loc[0, "date"] == "2026-11-26"


def test_parse_lines_skips_malformed():
    text = (
        'v_sh601766="1~中国中车~601766~6.76~6.67~6.69~1647022~0~0~0~0~0~0~0~0~0~0~0~0~0~'
        '0~0~0~0~0~0~0~0~0~~20261126161459~0.09~1.35~6.76~6.64~6.76/1647022/1105605999~'
        '1647022~110561~0.68~14.32";\nv_no_quote_here;\n'
    )
    rows = _parse_lines(text)
    assert len(rows) == 1
    assert rows[0]["code"] == "601766"
    assert pd.to_numeric(rows[0]["close"]) == 6.76
