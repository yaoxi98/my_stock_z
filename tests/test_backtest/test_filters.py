from stockz.backtest.filters import classify_board, is_limit_up, is_limit_down, can_buy, can_sell

def test_classify_board():
    assert classify_board("000001.SZ") == "main"
    assert classify_board("600519.SH") == "main"
    assert classify_board("002230.SZ") == "sme"
    assert classify_board("300750.SZ") == "chinext"
    assert classify_board("688001.SH") == "star"
    assert classify_board("430047.BJ") == "bj"

def test_is_limit_up():
    assert is_limit_up("000001.SZ", 9.8) == True
    assert is_limit_up("000001.SZ", 5.0) == False
    assert is_limit_up("300750.SZ", 19.8) == True
    assert is_limit_up("300750.SZ", 15.0) == False

def test_is_limit_down():
    assert is_limit_down("000001.SZ", -9.8) == True
    assert is_limit_down("000001.SZ", -5.0) == False

def test_can_buy():
    assert can_buy("000001.SZ", 3.0, 1000000) == True
    assert can_buy("000001.SZ", 9.8, 1000000) == False  # limit up
    assert can_buy("000001.SZ", 3.0, 0) == False  # suspended

def test_can_sell():
    assert can_sell("000001.SZ", -3.0, 1000000) == True
    assert can_sell("000001.SZ", -9.8, 1000000) == False  # limit down
    assert can_sell("000001.SZ", -3.0, 0) == False  # suspended
