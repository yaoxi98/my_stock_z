# StockZ — A股量化研究平台

个人量化研究平台，支持因子研究、策略开发、回测验证和线上监控的完整工作流。

## 架构

```
stockz/
├── data/        数据获取 + 存储 + DataRepo 抽象接口
├── factor/      因子注册表 + 验证器 (IC/IR/分层收益)
├── strategy/    信号生成层 (Scanner)
├── backtest/    回测执行层 (Executor + Engine)
└── research/    实验追踪 + 线上监控 + 通知
```

**依赖方向**：`data ← factor ← strategy ← backtest ← research`，严格单向。

**核心设计**：Scanner（信号生成）与 Executor（回测执行）通过信号 DataFrame 契约解耦，可任意组合。

## 快速开始

### 安装

```bash
cd my_stock_z
pip install -e ".[dev]"
```

### 配置

```bash
cp config/settings.yaml.example config/settings.yaml
# 编辑 config/settings.yaml，填入 tushare token
```

将数据库放到 `data/stock.db`（或修改 settings.yaml 中的路径）。

### 运行策略回测

```bash
python scripts/run_zhixing.py --start 2024-09-24 --end 2025-06-30
```

### 仅扫描信号

```bash
python scripts/run_zhixing.py --start 2025-01-01 --end 2025-06-30 --scan-only
```

### 用已有信号回测

```bash
python scripts/run_zhixing.py --bt-only --signals output/signals/zhixing_20250101_20250630.csv
```

## Notebook 研究

```python
from stockz.data import get_history, init_repo

init_repo("data/stock.db")
df = get_history("000001.SZ", "2024-01-01", "2025-06-30")
```

### 因子验证

```python
from stockz.factor import FactorRegistry, FactorValidator
from stockz.data import get_repo

factor = FactorRegistry.get("momentum_5d")
report = FactorValidator(factor, get_repo()).run("2023-01-01", "2025-06-30")
print(f"IC={report.ic_mean:.4f}, ICIR={report.icir:.3f}")
```

### 对比不同执行策略

```python
from stockz.backtest import BacktestEngine
from stockz.backtest.executors import SwingExecutor, FixedHoldExecutor
import pandas as pd

signals = pd.read_csv("output/signals/zhixing_20250101_20250630.csv")
engine = BacktestEngine.from_config()

r1 = engine.run(signals, get_repo(), executor_cls=SwingExecutor, stop_loss_pct=2.5)
r2 = engine.run(signals, get_repo(), executor_cls=FixedHoldExecutor, hold_days=5)

pd.DataFrame([r1.metrics, r2.metrics], index=["swing", "hold_5d"])
```

## CLI 命令

| 命令 | 功能 |
|------|------|
| `python scripts/fetch_data.py --codes 000001.SZ --adj-factor` | 增量获取数据（逐股票） |
| `python scripts/fetch_data.py --by-date` | 按交易日增量更新全市场（含换手率，日常用这个） |
| `python scripts/fetch_data.py --stock-list` | 刷新 stock_basic（ST 过滤依赖此表） |
| `python scripts/fetch_turnover.py` | 回填换手率（daily_basic，daily 接口不含该字段） |
| `python scripts/daily_update.py` | 每日收盘后增量更新（补日线/复权/指数/换手率，自带重试） |
| `python scripts/run_zhixing.py --start ... --end ...` | 知行策略扫描+回测 |
| `python scripts/train_model.py --export --train` | 导出训练数据+训练模型 |
| `python scripts/scan_intraday.py` | 盘后/盘中选股（用行情快照补当天 K 线）+ 推送飞书 |
| `python scripts/notify_signals.py` | 把某日信号 CSV 推送飞书（可 `--dry-run` 预览） |
| `python scripts/monitor.py` | 盘中实时扫描+通知 |

## 每日自动更新

`scripts/daily_update.py` 是收盘后增量更新的统一入口，已配置 cron 在工作日 18:00 自动执行：

```cron
0 18 * * 1-5 cd /home/ubuntu/stock && .venv/bin/python scripts/daily_update.py >> output/logs/daily_update.log 2>&1
```

它比裸跑 `fetch_data.py --by-date` 多做三件事：

1. **补齐任一张表**：以 `stock_history` / `adj_factor` / `index_history` 三张表里*最早*的进度日为准往后补，任一张落后都会重拉（写库是幂等 upsert，重跑安全）
2. **完整性校验**：确认目标日的日线、复权因子、指数都到齐，换手率缺失超过 0.5% 时自动用 `daily_basic` 回填
3. **数据源未发布就重试**：默认最多 3 次、间隔 20 分钟（Tushare 当天数据发布有时晚于 18:00）

其他用法：

```bash
python scripts/daily_update.py --attempts 1 --interval 0   # 只跑一次，手动补数据
python scripts/daily_update.py --index-code 000905.SH      # 换跟踪指数
```

排障：`tail -n 50 output/logs/daily_update.log`（cron 的 stdout）或 `output/logs/stockz.log`（全量日志）。退出码 0 = 数据已最新或当日非交易日，1 = 重试后仍未补齐。`crontab -l` 可查看/调整计划。


## 盘后选股与推送

2026-07-06 起沪深全部 A 股 + ETF 支持**盘后固定价格交易**：15:05–15:30 以当日收盘价撮合
成交。这让「收盘后算信号 → 按收盘价买入」成为可能，和回测的 `use_coc`（收盘价成交）口径
一致。因此定时任务排了两条：

```cron
3 15 * * 1-5 cd /home/ubuntu/stock && .venv/bin/python scripts/scan_intraday.py >> output/logs/intraday.log 2>&1
0 18 * * 1-5 cd /home/ubuntu/stock && .venv/bin/python scripts/daily_update.py >> output/logs/daily_update.log 2>&1
```

15:03 这条跑的是 `scan_intraday.py`：

- 用**腾讯行情快照**补当日 K 线（官方 Tushare 日线要 15:30 之后才入库）
- 收盘价/开高低与官方日线完全一致，成交量差 1 手以内（科创板单位已换算）
- 结果存 `output/signals/intraday_<日期>_<时分>.csv`，同时推送飞书
- 非交易日/节假日自动跳过；同一时间只允许一个实例运行

18:00 那条 `daily_update.py` 仍负责把官方日线、复权因子、指数、换手率落库，供回测和次日
盘前复核使用。

手动跑：

```bash
python scripts/scan_intraday.py --dry-run     # 只打印不推送
python scripts/scan_intraday.py --no-notify   # 存 CSV 不推送
python scripts/notify_signals.py --dry-run --date 2026-11-26
```

盘中（或收盘后）的名单只是「候选」，真正下单还要看大盘择时：`market_timing.enabled: true`
时，沪深 300 趋势线跌破多空线当日不开新仓，消息里会明确标注。

## 内置 Executor

| Executor | 说明 |
|----------|------|
| `SwingExecutor` | 知行短线波段：止损 + 超时离场 + 涨停顺延（`timeout_days` / `day3_not_up_exit` 可配） |
| `FixedHoldExecutor` | 固定持有 N 日后卖出 |
| `TrailingStopExecutor` | 追踪止盈（盈利激活后回撤卖出） |

## 内置因子

| 因子 | 类别 | 说明 |
|------|------|------|
| momentum_5d / momentum_20d | price_volume | 动量 |
| vol_surprise | price_volume | 量能异动 |
| turnover_mean_5d | price_volume | 平均换手率 |
| price_position_20 | price_volume | 价格位置 |
| rsi_14 | technical | RSI |
| volatility_20d | technical | 已实现波动率 |
| atr_pct | technical | 归一化 ATR |

## 测试

```bash
pytest tests/ -v
```

## 项目结构

```
my_stock_z/
├── config/            配置文件
│   ├── settings.yaml.example
│   ├── strategy/zhixing.yaml
│   ├── backtest/default.yaml
│   └── holidays.json
├── stockz/            Python 包
├── scripts/           CLI 入口
├── tests/             测试
├── notebooks/         Jupyter 研究
├── experiments/       实验记录（自动生成）
├── output/            运行产出（自动生成）
└── data/              数据文件（gitignore）
```

## 版本规划

- `v0.1.0` ✅ 架构完整 + 知行策略可用
- `v0.2.0` 多因子策略迁移 / Executor 增强
- `v0.3.0` Web 可视化 dashboard
- `v1.0.0` 生产稳定版

## 技术栈

- Python 3.12+
- pandas / numpy — 数据处理
- backtrader — 事件驱动回测
- xgboost — ML 评分模型
- tushare — A股数据源
- SQLite — 本地数据存储
