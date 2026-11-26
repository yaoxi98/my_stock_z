"""执行策略基类"""
import logging

import backtrader as bt
import pandas as pd

from stockz.backtest.filters import can_buy, can_sell

logger = logging.getLogger(__name__)


class BaseSwingExecutor(bt.Strategy):
    """波段执行策略基类"""

    params = (
        ("signals", None),
        ("max_positions", 5),
        ("min_score", 0.0),
        ("lot_size", 100),
        ("code_map", None),
        ("index_timing", True),
    )

    def __init__(self):
        self._trade_log = []
        self._closed_trades = []
        self._open_sizes = {}
        self._sell_reasons = {}
        self._positions = {}
        self._signal_map = {}
        self._idx_timing_map = {}
        if self.p.signals is not None:
            for _, row in self.p.signals.iterrows():
                date_str = str(row["date"])[:10]
                code = row["code"]
                score = float(row.get("score", row.get("weight", 0)))
                if date_str not in self._signal_map:
                    self._signal_map[date_str] = []
                self._signal_map[date_str].append((code, score))
                if "idx_trend_vs_multi" in row.index:
                    self._idx_timing_map[date_str] = float(row["idx_trend_vs_multi"])
            for date_str in self._signal_map:
                self._signal_map[date_str].sort(key=lambda x: x[1], reverse=True)
        self._code_map = self.p.code_map or {}
        self._code_to_data = {}
    def prenext(self):
        self.next()

    def nextstart(self):
        for data in self.datas:
            code = self._get_code(data)
            self._code_to_data[code] = data
        self.next()

    def _refresh_code_map(self):
        for data in self.datas:
            if len(data) > 0:
                code = self._get_code(data)
                if code not in self._code_to_data:
                    self._code_to_data[code] = data

    def _find_candidates(self, date_str: str) -> list:
        return self._signal_map.get(date_str, [])

    def _get_code(self, data) -> str:
        name = data._name
        return self._code_map.get(name, name)

    def _find_data(self, code: str):
        if code in self._code_to_data:
            return self._code_to_data[code]
        for data in self.datas:
            if self._get_code(data) == code:
                self._code_to_data[code] = data
                return data
        return None

    def _get_pct_change(self, data) -> float:
        try:
            return data.pct_change_raw[0]
        except Exception:
            if len(data) > 1 and data.close[-1] > 0:
                return (data.close[0] / data.close[-1] - 1) * 100
            return 0.0

    def _build_position_info(self, data, price, current_date) -> dict:
        return {
            "data": data,
            "buy_price": price,
            "buy_date": current_date,
            "hold_days": 1,
        }
    def _execute_buy(self, candidates: list, date_str: str, current_date) -> int:
        if self.p.index_timing and self._idx_timing_map:
            timing_val = self._idx_timing_map.get(date_str)
            if timing_val is not None and timing_val < 0:
                return 0

        available_slots = self.p.max_positions - len(self._positions)
        if available_slots <= 0 or not candidates:
            return 0

        portfolio_value = self.broker.getvalue()
        slot_value = portfolio_value / self.p.max_positions
        bought = 0

        for code, score in candidates:
            if bought >= available_slots:
                break
            if score < self.p.min_score:
                break
            if code in self._positions:
                continue
            data = self._find_data(code)
            if data is None or len(data) == 0:
                continue
            price = data.close[0]
            if price <= 0:
                continue
            pct_change = self._get_pct_change(data)
            volume = data.volume[0]
            if not can_buy(code, pct_change, volume):
                continue
            target_shares = int(slot_value / price)
            target_shares = (target_shares // self.p.lot_size) * self.p.lot_size
            if target_shares <= 0:
                continue
            self.buy(data, size=target_shares)
            self._positions[code] = self._build_position_info(data, price, current_date)
            self._trade_log.append({
                "date": date_str, "code": code, "action": "buy",
                "reason": f"score={score:.4f}", "size": target_shares,
                "price": price, "volume": volume,
                "open": data.open[0], "high": data.high[0], "low": data.low[0],
            })
            bought += 1
        return bought

    def _do_sell(self, code: str, reason: str, date_str: str):
        pos_info = self._positions[code]
        data = pos_info["data"]
        pct_change = self._get_pct_change(data)
        volume = data.volume[0]
        if not can_sell(code, pct_change, volume):
            return False
        pos = self.getposition(data)
        if pos.size > 0:
            self._sell_reasons[code] = reason
            self.close(data)
            self._trade_log.append({
                "date": date_str, "code": code, "action": "sell",
                "reason": reason, "size": -pos.size,
                "price": data.close[0], "volume": data.volume[0],
                "open": data.open[0], "high": data.high[0], "low": data.low[0],
            })
            del self._positions[code]
            return True
        return False
    def notify_trade(self, trade):
        if trade.justopened:
            self._open_sizes[trade.ref] = trade.size
            return
        if not trade.isclosed:
            return
        code = self._get_code(trade.data)
        size = self._open_sizes.pop(trade.ref, 0)
        buy_price = trade.price
        sell_price = buy_price + trade.pnl / size if size else 0
        sell_reason = self._sell_reasons.pop(code, "")
        sell_date = bt.num2date(trade.dtclose).strftime("%Y-%m-%d")
        self._closed_trades.append({
            "code": code,
            "buy_date": bt.num2date(trade.dtopen).strftime("%Y-%m-%d"),
            "buy_price": round(buy_price, 4),
            "size": size,
            "sell_date": sell_date,
            "sell_price": round(sell_price, 4),
            "sell_reason": sell_reason,
            "pnl_gross": round(trade.pnl, 2),
            "pnl_net": round(trade.pnlcomm, 2),
            "commission": round(trade.commission, 2),
        })

    def stop(self):
        logger.info(f"策略结束: {len(self._trade_log)} 笔下单, {len(self._closed_trades)} 笔完成")

    def get_trade_log(self) -> pd.DataFrame:
        if not self._trade_log:
            return pd.DataFrame(columns=["date","code","action","reason","size","price","volume","open","high","low"])
        return pd.DataFrame(self._trade_log)

    def get_closed_trades(self) -> pd.DataFrame:
        if not self._closed_trades:
            return pd.DataFrame(columns=["code","buy_date","buy_price","size","sell_date","sell_price","sell_reason","pnl_gross","pnl_net","commission"])
        return pd.DataFrame(self._closed_trades)
