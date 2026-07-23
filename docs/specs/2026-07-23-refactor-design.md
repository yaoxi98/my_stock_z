# Stock 量化平台重构设计

## 概述

将 `/Users/yaoxi02/mycode/stock` 重构为 `/Users/yaoxi02/mycode/my_stock_z`，目标：

- 高内聚低耦合：数据、因子、策略、回测、研究各模块独立
- Scanner 与 Executor 解耦：信号生成和回测执行可任意组合
- Notebook 友好：3 行代码完成一个研究动作
- 去掉 qlib 依赖：纯 pandas/numpy 实现因子计算
- 保留 backtrader 作为回测引擎

## 决策记录

| 决策项 | 选择 | 理由 |
|--------|------|------|
| qlib 依赖 | 去掉，纯 pandas | 降低复杂度，减少数据格式转换 |
| 回测引擎 | 保留 backtrader | 事件驱动回测成熟可靠 |
| 迁移策略 | 仅知行砖形图 | 聚焦核心，多因子后续再加 |
| 数据存储 | SQLite + 抽象接口 | 轻量且未来可换引擎 |
| 架构模式 | 领域驱动分包 | 清晰度与实用性最佳平衡 |

## 项目结构

```
my_stock_z/
├── pyproject.toml
├── config/
│   ├── settings.yaml              # 全局配置（DB路径、tushare token、日志）
│   ├── strategy/
│   │   └── zhixing.yaml           # 知行策略参数
│   ├── backtest/
│   │   └── default.yaml           # 回测默认参数
│   └── holidays.json              # 交易日历
│
├── stockz/                        # Python 包根
│   ├── __init__.py
│   ├── data/                      # 数据层
│   │   ├── __init__.py
│   │   ├── api.py                 # 便捷门面（get_history 等）
│   │   ├── repo.py                # DataRepo 抽象基类
│   │   ├── sqlite_repo.py         # SQLite 实现（含前复权/不复权）
│   │   ├── fetcher.py             # TushareFetcher
│   │   ├── storage.py             # SQLiteStorage（写入层）
│   │   ├── calendar.py            # 交易日历工具
│   │   └── types.py               # 数据类型 dataclass
│   │
│   ├── factor/                    # 因子研究框架
│   │   ├── __init__.py            # FactorRegistry + 便捷导入
│   │   ├── base.py                # BaseFactor ABC
│   │   ├── registry.py            # 注册表（自动发现 + 检索）
│   │   ├── validator.py           # IC/IR/分层收益验证
│   │   └── library/               # 内置因子库
│   │       ├── price_volume.py    # 量价因子
│   │       ├── technical.py       # 技术指标因子
│   │       └── fundamental.py     # 基本面因子
│   │
│   ├── strategy/                  # 信号生成层（Scanner）
│   │   ├── __init__.py
│   │   ├── base.py                # BaseScanner ABC
│   │   ├── zhixing/               # 知行砖形图策略
│   │   │   ├── __init__.py
│   │   │   ├── indicators.py      # 砖形图+趋势线+多空线+软因子
│   │   │   ├── scanner.py         # 信号扫描（硬约束+评分）
│   │   │   └── scorer.py          # 评分器（规则/ML/组合）
│   │   └── _template/             # 新策略模板
│   │
│   ├── backtest/                  # 回测执行层
│   │   ├── __init__.py
│   │   ├── engine.py              # BacktestEngine
│   │   ├── feeds.py               # SQLite → backtrader 数据适配
│   │   ├── commission.py          # A股手续费模型
│   │   ├── filters.py             # 涨跌停/停牌/板块判断
│   │   ├── report.py              # HTML 报告生成
│   │   └── executors/             # 执行策略（backtrader Strategy 子类）
│   │       ├── __init__.py
│   │       ├── base.py            # BaseSwingExecutor
│   │       ├── swing.py           # SwingExecutor（止损+超时+涨停顺延）
│   │       ├── fixed_hold.py      # FixedHoldExecutor（持有N日）
│   │       └── trailing.py        # TrailingStopExecutor（追踪止盈）
│   │
│   ├── research/                  # 研究 + 实验管理
│   │   ├── __init__.py
│   │   ├── experiment.py          # ExperimentTracker（版本化实验记录）
│   │   ├── monitor.py             # 线上监控（实时扫描+通知）
│   │   └── notifier.py            # 通知渠道（飞书/文件）
│   │
│   └── utils/                     # 公共工具
│       ├── __init__.py
│       ├── config.py              # 配置加载
│       └── logger.py              # 统一日志
│
├── scripts/                       # CLI 入口
│   ├── fetch_data.py
│   ├── run_zhixing.py
│   ├── train_model.py
│   ├── predict.py
│   └── monitor.py
│
├── notebooks/                     # Jupyter 研究环境
│   ├── 01_data_explore.ipynb
│   ├── 02_factor_research.ipynb
│   └── 03_strategy_backtest.ipynb
│
├── experiments/                   # 实验记录（自动生成）
├── output/                        # 运行产出
│   ├── models/
│   ├── reports/
│   └── signals/
└── tests/
```

## 模块依赖关系

严格单向依赖，不逆流：

```
data ← factor ← strategy ← backtest ← research
 ↑                                        ↑
 └──────────── utils（被所有模块使用）───────┘
```

- `data`：不依赖任何业务模块
- `factor`：仅依赖 `data`（获取行情计算因子）
- `strategy`：依赖 `data`（读行情）+ `factor`（可选，用因子做评分）
- `backtest`：依赖 `data`（喂数据）+ 接收 strategy 产出的信号 DataFrame
- `research`：依赖 `backtest`（获取回测结果）+ `strategy`（线上监控调用 scanner）

**关键解耦点**：strategy 和 backtest 之间通过 **信号 DataFrame 契约** 解耦，不直接互相导入。

## 核心接口设计

### 数据层（stockz/data/）

#### DataRepo 抽象

```python
# stockz/data/repo.py
from abc import ABC, abstractmethod
import pandas as pd

class DataRepo(ABC):
    """数据访问抽象接口，策略/因子/回测通过此接口获取数据"""

    @abstractmethod
    def get_history(self, code: str, start: str, end: str, adj: bool = True) -> pd.DataFrame:
        """
        获取单只股票行情。
        adj=True: 前复权；adj=False: 不复权（原始价格）
        返回列：date, open, high, low, close, volume, amount, pct_change, turnover
        """

    @abstractmethod
    def get_market_history(self, codes: list[str] | None, start: str, end: str,
                           adj: bool = True) -> pd.DataFrame:
        """批量获取行情。codes=None 时返回全市场。含 code 列。"""

    @abstractmethod
    def get_index_history(self, code: str, start: str, end: str) -> pd.DataFrame:
        """获取指数数据（沪深300等，用于市场择时）"""

    @abstractmethod
    def get_stock_list(self, date: str = None) -> pd.DataFrame:
        """股票列表：code, name, board, list_date"""
```

#### 便捷 API（Notebook 首选入口）

```python
# stockz/data/api.py
from stockz.data.repo import DataRepo
from stockz.data.sqlite_repo import SQLiteDataRepo

_repo: DataRepo | None = None

def get_repo() -> DataRepo:
    """获取全局 DataRepo 单例（懒加载，自动读取 config/settings.yaml）"""

def get_history(code: str, start: str, end: str, adj: bool = True) -> pd.DataFrame:
    return get_repo().get_history(code, start, end, adj)

def get_market(codes: list[str] | None, start: str, end: str, adj: bool = True) -> pd.DataFrame:
    return get_repo().get_market_history(codes, start, end, adj)

def get_index(code: str, start: str, end: str) -> pd.DataFrame:
    return get_repo().get_index_history(code, start, end)

def stock_list(date: str = None) -> pd.DataFrame:
    return get_repo().get_stock_list(date)
```

#### SQLite 实现

```python
# stockz/data/sqlite_repo.py
class SQLiteDataRepo(DataRepo):
    def __init__(self, db_path: str):
        self._db_path = db_path

    def get_history(self, code, start, end, adj=True):
        # 查询 stock_history 表
        # adj=True 时 JOIN adj_factor 表，应用前复权公式：
        #   price_adj = price * (adj_factor_today / adj_factor_latest)
        # adj=False 时返回原始价格
        ...
```

前复权逻辑统一收敛在 `SQLiteDataRepo` 内部，其他模块不需要关心复权细节。

### 因子层（stockz/factor/）

#### BaseFactor

```python
# stockz/factor/base.py
from abc import ABC, abstractmethod
import pandas as pd

class BaseFactor(ABC):
    name: str              # 唯一标识，如 "momentum_5d"
    description: str       # 因子说明
    category: str          # price_volume / technical / fundamental
    lookback: int = 0      # 需要的历史回看天数

    @abstractmethod
    def compute(self, df: pd.DataFrame) -> pd.Series:
        """
        输入：单只股票 OHLCV DataFrame（日期升序）
             列：date, open, high, low, close, volume, amount, pct_change, turnover
        输出：与 df 等长的 Series，index 对齐
        """

    def compute_market(self, market_df: pd.DataFrame) -> pd.DataFrame:
        """
        批量截面计算（默认按 code 分组调用 compute，可重写优化性能）
        输入：含 code 列的 DataFrame
        输出：DataFrame(date, code, factor_value)
        """
        return market_df.groupby("code").apply(
            lambda g: self.compute(g.reset_index(drop=True))
        ).reset_index(name=self.name)
```

#### FactorRegistry

```python
# stockz/factor/registry.py
class FactorRegistry:
    _factors: dict[str, BaseFactor] = {}

    @classmethod
    def register(cls, factor_cls: type) -> type:
        """装饰器用法：@FactorRegistry.register"""
        instance = factor_cls()
        cls._factors[instance.name] = instance
        return factor_cls

    @classmethod
    def get(cls, name: str) -> BaseFactor: ...

    @classmethod
    def list(cls, category: str = None) -> list[BaseFactor]: ...

    @classmethod
    def compute_batch(cls, names: list[str], market_df: pd.DataFrame) -> pd.DataFrame:
        """批量计算多个因子，返回宽表 (date, code, factor1, factor2, ...)"""
```

#### FactorValidator

```python
# stockz/factor/validator.py
from dataclasses import dataclass

@dataclass
class FactorReport:
    ic_mean: float
    icir: float
    ic_positive_ratio: float
    quantile_returns: pd.DataFrame
    report_path: str | None

class FactorValidator:
    def __init__(self, factor: BaseFactor, data_repo: DataRepo): ...

    def run(self, start: str, end: str, horizon: int = 5) -> FactorReport:
        """完整验证流程"""

    def ic_series(self, horizon: int = 5) -> pd.Series:
        """逐日截面 Rank IC"""

    def ic_summary(self) -> dict:
        """IC均值 / ICIR / IC>0比例"""

    def quantile_returns(self, n_quantiles: int = 5) -> pd.DataFrame:
        """N 分组累计收益"""

    def report_html(self, save_path: str = None) -> str:
        """生成因子验证 HTML 报告"""
```

### 策略层（stockz/strategy/）— 信号生成

#### BaseScanner

```python
# stockz/strategy/base.py
from abc import ABC, abstractmethod
import pandas as pd
from stockz.data.repo import DataRepo

class BaseScanner(ABC):
    """信号生成器：给定日期范围，输出买入信号表"""

    @abstractmethod
    def scan(self, start: str, end: str, data_repo: DataRepo) -> pd.DataFrame:
        """
        返回 DataFrame，必须包含列：date, code, score
        可包含额外列供分析使用，Executor 只关注上述三列
        """

    @classmethod
    def from_config(cls, config_path: str = None) -> "BaseScanner":
        """从配置文件实例化（便捷方法）"""
```

#### 信号 DataFrame 契约

Scanner 与 Executor 之间的唯一通信协议：

| 列名 | 类型 | 必需 | 说明 |
|------|------|------|------|
| date | str (YYYYMMDD) | 是 | 信号日期 |
| code | str | 是 | 股票代码 |
| score | float | 是 | 评分（排序优先级） |
| 其他列 | any | 否 | Scanner 自由添加，Executor 可忽略 |

#### 知行策略实现

```python
# stockz/strategy/zhixing/scanner.py
class ZhixingScanner(BaseScanner):
    def __init__(self, config: dict): ...

    def scan(self, start: str, end: str, data_repo: DataRepo) -> pd.DataFrame:
        """
        流程：
        1. 加载全市场行情（data_repo.get_market_history）
        2. 计算指标（indicators.compute_all）
        3. 应用硬约束过滤
        4. 评分排序（scorer）
        5. 输出 top-N 信号
        """
```

### 回测层（stockz/backtest/）— 执行层

#### BacktestEngine

```python
# stockz/backtest/engine.py
from dataclasses import dataclass

@dataclass
class BacktestResult:
    metrics: dict              # sharpe, annual_return, max_drawdown, calmar, win_rate, profit_factor
    trades: pd.DataFrame       # 逐笔交易记录
    equity_curve: pd.Series    # 每日净值
    monthly_returns: pd.DataFrame
    config_snapshot: dict
    report_path: str | None = None

    def generate_report(self, save_dir: str = "output/reports") -> str:
        """生成 HTML 报告，返回路径"""

    def summary(self) -> str:
        """打印摘要"""

class BacktestEngine:
    def __init__(self, db_path: str, config: dict = None): ...

    def run(self, signals: pd.DataFrame,
            executor_cls: type = None,
            start: str = None, end: str = None,
            use_coc: bool = True,
            **executor_params) -> BacktestResult:
        """
        signals: 任意 scanner 产出的信号表
        executor_cls: 执行策略类（默认 SwingExecutor）
        executor_params: 透传给执行策略
        """

    def optimize(self, signals: pd.DataFrame, executor_cls: type,
                 param_grid: dict) -> list[BacktestResult]:
        """网格搜索参数优化"""

    @classmethod
    def from_config(cls) -> "BacktestEngine":
        """从配置文件实例化"""
```

#### Executor 体系

```python
# stockz/backtest/executors/base.py
import backtrader as bt

class BaseSwingExecutor(bt.Strategy):
    """执行策略基类：接收信号 DataFrame，执行买卖规则"""
    params = (
        ('signals', None),          # DataFrame(date, code, score)
        ('max_positions', 5),
        ('lot_size', 100),
    )
    # 公共逻辑：信号解析（_signal_map）、买入执行、持仓管理、交易记录

# stockz/backtest/executors/swing.py
class SwingExecutor(BaseSwingExecutor):
    """短线波段：止损 + 超时 + 涨停顺延"""
    params = BaseSwingExecutor.params + (
        ('stop_loss_pct', 0.025),
        ('timeout_days', 4),
        ('day3_not_up_exit', True),
    )

# stockz/backtest/executors/fixed_hold.py
class FixedHoldExecutor(BaseSwingExecutor):
    """固定持有 N 日后卖出"""
    params = BaseSwingExecutor.params + (
        ('hold_days', 5),
    )

# stockz/backtest/executors/trailing.py
class TrailingStopExecutor(BaseSwingExecutor):
    """纯追踪止盈"""
    params = BaseSwingExecutor.params + (
        ('trail_pct', 0.05),
        ('activate_pct', 0.10),
    )
```

### 研究层（stockz/research/）

#### ExperimentTracker

```python
# stockz/research/experiment.py
class ExperimentTracker:
    def __init__(self, base_dir: str = "experiments"): ...

    def new_run(self, strategy_name: str, config: dict) -> "RunContext":
        """创建 experiments/{strategy_name}/v{YYYYMMDD}_{SEQ}/ 目录"""

    def list_runs(self, strategy_name: str) -> pd.DataFrame:
        """列出所有实验：version, date, sharpe, annual_return, max_drawdown, win_rate"""

    def compare(self, run_ids: list[str]) -> pd.DataFrame:
        """多实验指标对比表"""

    def best(self, strategy_name: str, metric: str = "sharpe_ratio") -> str:
        """返回最佳实验版本号"""

class RunContext:
    """上下文管理器"""
    def save_result(self, result: BacktestResult): ...
    def save_signals(self, signals: pd.DataFrame): ...
    def add_note(self, text: str): ...
    def tag(self, label: str): ...
    def __enter__(self): return self
    def __exit__(self, *args): ...
```

实验目录结构：
```
experiments/zhixing/
├── v20260701_001/
│   ├── config_snapshot.yaml
│   ├── metrics.json
│   ├── signals.csv
│   ├── report.html
│   └── notes.md
├── v20260715_002/
└── README.md              # 自动维护的对比摘要表
```

#### RealtimeMonitor

```python
# stockz/research/monitor.py
class RealtimeMonitor:
    def __init__(self, scanner: BaseScanner, data_repo: DataRepo,
                 notifiers: list["Notifier"]): ...

    def run_daily(self, top_n: int = 10):
        """执行当日扫描 + 发送通知"""

    def schedule(self, run_time: str = "14:50"):
        """注册定时任务（工作日指定时间执行）"""

# stockz/research/notifier.py
class Notifier(ABC):
    @abstractmethod
    def send(self, signals: pd.DataFrame, title: str): ...

class FeishuNotifier(Notifier): ...
class FileNotifier(Notifier): ...
```

## 配置管理

### 配置文件

```yaml
# config/settings.yaml
database:
  path: "data/stock.db"         # 相对于项目根

tushare:
  token: "${TUSHARE_TOKEN}"     # 支持环境变量

logging:
  level: INFO
  file: "output/logs/stockz.log"
```

```yaml
# config/strategy/zhixing.yaml
scanner:
  brick_threshold: 2.0
  red_brick_ratio: 0.7
  max_pct_change: 0.08
  ma_periods: [14, 28, 57, 114]
  top_n: 10
  universe:
    exclude_st: true
    min_list_days: 60
    min_price: 3.0
    boards: ["main", "sme", "gem"]

scorer:
  type: "rule"                   # rule / ml / composite
  weights:
    volume_trend: 0.3
    pct_gaussian: 0.2
    upper_shadow: 0.2
    trend_proximity: 0.3

executor:
  stop_loss_pct: 0.025
  timeout_days: 4
  day3_not_up_exit: true
  max_positions: 5

market_timing:
  index_code: "000300.SH"
  enabled: true
```

```yaml
# config/backtest/default.yaml
cash: 1000000
commission:
  rate: 0.00025
  stamp_tax: 0.001
  min_fee: 5
slippage: 0.001
use_coc: true
```

### 配置加载

```python
# stockz/utils/config.py
import yaml, os
from pathlib import Path

def get_project_root() -> Path:
    """向上查找 pyproject.toml 定位项目根"""

def load_config(name: str = "settings") -> dict:
    """加载 config/{name}.yaml，支持 ${ENV_VAR} 替换"""

def load_strategy_config(strategy_name: str) -> dict:
    """加载 config/strategy/{strategy_name}.yaml"""

def load_backtest_config(name: str = "default") -> dict:
    """加载 config/backtest/{name}.yaml"""

def get_db_path() -> str:
    """便捷方法：返回数据库绝对路径"""
```

## Notebook 使用示例

### 数据探索

```python
from stockz.data import get_history, get_market, stock_list

# 单只股票
df = get_history("000001.SZ", "2024-01-01", "2025-12-31")
df[["close", "volume"]].plot(secondary_y="volume")

# 全市场
market = get_market(None, "2025-01-01", "2025-06-30")
```

### 因子研究

```python
from stockz.factor import FactorRegistry
from stockz.factor.validator import FactorValidator
from stockz.data import get_repo

# 验证已有因子
report = FactorValidator(FactorRegistry.get("momentum_5d"), get_repo()).run("2023-01-01", "2025-12-31")
print(f"IC={report.ic_mean:.4f}, ICIR={report.icir:.3f}")

# 快速自定义新因子
from stockz.factor.base import BaseFactor

@FactorRegistry.register
class VolRatio(BaseFactor):
    name = "vol_ratio_5d"
    description = "5日量比"
    category = "price_volume"
    lookback = 25

    def compute(self, df):
        return df["volume"] / df["volume"].rolling(20).mean()

report = FactorValidator(VolRatio(), get_repo()).run("2023-01-01", "2025-12-31")
```

### 策略回测

```python
from stockz.strategy.zhixing import ZhixingScanner
from stockz.backtest import BacktestEngine
from stockz.backtest.executors import SwingExecutor, FixedHoldExecutor
from stockz.data import get_repo

# 生成信号
scanner = ZhixingScanner.from_config()
signals = scanner.scan("2024-06-01", "2025-06-01", get_repo())

# 回测
engine = BacktestEngine.from_config()
r1 = engine.run(signals, executor_cls=SwingExecutor, stop_loss_pct=0.025)
r2 = engine.run(signals, executor_cls=FixedHoldExecutor, hold_days=5)

# 对比
import pandas as pd
pd.DataFrame([r1.metrics, r2.metrics], index=["swing", "hold_5d"])
```

### 实验记录

```python
from stockz.research.experiment import ExperimentTracker

tracker = ExperimentTracker()
with tracker.new_run("zhixing", config) as run:
    result = engine.run(signals, executor_cls=SwingExecutor)
    run.save_result(result)
    run.save_signals(signals)
    run.tag("v2.1-调低止损")

# 历史对比
tracker.list_runs("zhixing")
```

## 从旧项目迁移映射

| 旧项目文件 | 新项目位置 | 变化说明 |
|-----------|-----------|---------|
| `data_fetch/stock/fetcher.py` | `stockz/data/fetcher.py` | 清理 akshare 注释，保留 TushareFetcher |
| `data_fetch/stock/storage.py` | `stockz/data/storage.py` | 仅保留写入逻辑 |
| `data_fetch/stock/utils.py` | `stockz/data/calendar.py` | 交易日历独立出来 |
| `data_fetch/config/holidays.json` | `config/holidays.json` | 配置集中 |
| `zhixing_strategy/indicators.py` | `stockz/strategy/zhixing/indicators.py` | 直接迁移 |
| `zhixing_strategy/scanner.py` | `stockz/strategy/zhixing/scanner.py` | 删除 classify_board 实现，改用 backtest.filters |
| `zhixing_strategy/scorer.py` | `stockz/strategy/zhixing/scorer.py` | 直接迁移 |
| `zhixing_strategy/backtest_strategy.py` | `stockz/backtest/executors/swing.py` | 重构为继承 BaseSwingExecutor |
| `bt_engine/engine.py` | `stockz/backtest/engine.py` | 泛化支持任意 executor_cls |
| `bt_engine/filters.py` | `stockz/backtest/filters.py` | classify_board 改公开 |
| `bt_engine/commission.py` | `stockz/backtest/commission.py` | 直接迁移 |
| `bt_engine/report.py` | `stockz/backtest/report.py` | 直接迁移 |
| `bt_engine/feeds/sqlite_feed.py` | `stockz/backtest/feeds.py` | 前复权逻辑移入 data 层 |
| `bt_engine/experiment.py` | `stockz/research/experiment.py` | 迁移 + 增强 |
| `zhixing_strategy/online/` | `stockz/research/monitor.py` + `notifier.py` | 重构为 RealtimeMonitor |
| `factors/` | `stockz/factor/` | 重新设计，保留因子逻辑 |
| `run_zhixing.py` | `scripts/run_zhixing.py` | 精简为调用各模块 |
| `export_training_data.py` | `scripts/train_model.py` | 合并训练相关逻辑 |
| `predict_next.py` | `scripts/predict.py` | 迁移 |

## 不迁移的部分

| 旧项目文件/模块 | 原因 |
|----------------|------|
| `strategy/`（多因子） | 本次不迁移，后续需要时再加 |
| `run_pipeline.py` | 多因子入口，不迁移 |
| `data_fetch/web/` | Flask 可视化 dashboard，后续按需迁移 |
| qlib 相关代码 | `data_converter.py`, `qlib_handler.py` 等全部不迁移 |
| `analysis.ipynb` | 旧 notebook，新项目重新创建 |
