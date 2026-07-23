"""固定持有N日执行器"""
from stockz.backtest.executors.base import BaseSwingExecutor


class FixedHoldExecutor(BaseSwingExecutor):
    """固定持有 N 日后卖出"""

    params = (
        ("hold_days", 5),
    )

    def next(self):
        current_date = self.datas[0].datetime.date(0)
        date_str = current_date.strftime("%Y-%m-%d")
        self._refresh_code_map()

        # Check exits
        codes_to_sell = []
        for code, pos_info in list(self._positions.items()):
            data = pos_info["data"]
            if len(data) == 0:
                continue
            pos_info["hold_days"] += 1
            if pos_info["hold_days"] >= self.p.hold_days:
                codes_to_sell.append((code, "timeout"))

        for code, reason in codes_to_sell:
            self._do_sell(code, reason, date_str)

        # Buy
        candidates = self._find_candidates(date_str)
        self._execute_buy(candidates, date_str, current_date)
