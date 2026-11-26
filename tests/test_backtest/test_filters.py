from stockz.backtest.filters import can_buy, can_sell, classify_board, is_limit_down, is_limit_up


def test_classify_board():
    assert classify_board("000001.SZ") == "main"
    assert classify_board("600519.SH") == "main"
    assert classify_board("002230.SZ") == "sme"
    assert classify_board("300750.SZ") == "chinext"
    assert classify_board("688001.SH") == "star"
    assert classify_board("430047.BJ") == "bj"

def test_is_limit_up():
    assert is_limit_up("000001.SZ", 9.8)
    assert not is_limit_up("000001.SZ", 5.0)
    assert is_limit_up("300750.SZ", 19.8)
    assert not is_limit_up("300750.SZ", 15.0)

def test_is_limit_down():
    assert is_limit_down("000001.SZ", -9.8)
    assert not is_limit_down("000001.SZ", -5.0)

def test_can_buy():
    assert can_buy("000001.SZ", 3.0, 1000000)
    assert not can_buy("000001.SZ", 9.8, 1000000)  # limit up
    assert not can_buy("000001.SZ", 3.0, 0)  # suspended

def test_can_sell():
    assert can_sell("000001.SZ", -3.0, 1000000)
    assert not can_sell("000001.SZ", -9.8, 1000000)  # limit down
    assert not can_sell("000001.SZ", -3.0, 0)  # suspended
