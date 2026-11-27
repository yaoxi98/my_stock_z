"""
批量选股扫描器

流程:
1. 从 DataRepo 一次性加载全市场数据（含预热期）
2. 按股票分组计算指标
3. 过滤股票池（最低价/成交额/板块）
4. 应用4条硬约束
5. 软约束打分
6. 每日取 top_n 输出

输出格式与现有 signals.csv 完全兼容: date, code, score
"""

import logging
from pathlib import Path

import pandas as pd

from stockz.backtest.filters import classify_board
from stockz.data.repo import DataRepo
from stockz.strategy.base import BaseScanner

from .indicators import compute_all_indicators
from .scorer import FEATURE_COLS, BaseScorer, MLScorer, RuleBasedScorer

logger = logging.getLogger(__name__)


def _process_one_stock(code, group: pd.DataFrame, brick_window: int,
                       brick_threshold: float, ema_period: int,
                       ma_periods) -> pd.DataFrame:
    """单只股票的指标计算（模块级函数，供多进程调用）

    pandas>=3.0 的 groupby 不再把分组列带入分组数据，这里显式回填 code，
    以兼容 pandas 2.x / 3.x。
    """
    g = group.sort_values("date")
    if "code" not in g.columns:
        g = g.assign(code=code)
    g = compute_all_indicators(
        g,
        brick_window=brick_window,
        brick_threshold=brick_threshold,
        ema_period=ema_period,
        ma_periods=ma_periods,
    )
    # 在分股票内计算 amount_ma20，避免 scan_signals 再做全表 transform
    if "amount" in g.columns:
        g["amount_ma20"] = g["amount"].rolling(20, min_periods=5).mean()
    return g


def compute_index_features(
    df: pd.DataFrame,
    ema_period: int = 10,
    ma_periods: tuple[int, ...] | list[int] = (14, 28, 57, 114),
) -> pd.DataFrame:
    """计算指数的市场环境特征（知行趋势线 vs 多空线、动量、量比）

    从 _load_index_features 抽出来，便于「历史指数 + 盘中快照」这类临时拼接的数据
    复用同一套口径，避免两处公式各写一遍。

    Args:
        df: index_history 结构的数据（date/close[/volume]），date 在索引或列均可
        ema_period: 趋势线 EMA 周期（双层 EMA）
        ma_periods: 多空线的均线周期组合

    Returns:
        以 date(str) 为索引的特征表：
        idx_ret_5d, idx_ret_20d, idx_vs_ma20, idx_vs_ma60,
        idx_vol_ratio, idx_trend_line, idx_multi_ma, idx_trend_vs_multi
    """
    if "date" not in df.columns and df.index.name == "date":
        df = df.reset_index()
    df = df.sort_values("date").reset_index(drop=True)
    c = df["close"]
    v = df["volume"] if "volume" in df.columns else pd.Series(0.0, index=df.index)

    # 基础动量与均线偏离
    df["idx_ret_5d"] = c.pct_change(5)
    df["idx_ret_20d"] = c.pct_change(20)
    ma20 = c.rolling(20, min_periods=10).mean()
    ma60 = c.rolling(60, min_periods=30).mean()
    df["idx_vs_ma20"] = c / ma20.replace(0, pd.NA) - 1
    df["idx_vs_ma60"] = c / ma60.replace(0, pd.NA) - 1
    v20 = v.rolling(20, min_periods=10).mean().replace(0, pd.NA)
    df["idx_vol_ratio"] = v.rolling(5, min_periods=3).mean() / v20

    # 指数知行趋势线（EMA(EMA(close, n), n)）
    ema1 = c.ewm(span=ema_period, adjust=False).mean()
    df["idx_trend_line"] = ema1.ewm(span=ema_period, adjust=False).mean()

    # 指数知行多空线（多条均线的均值）
    ma_cols = []
    for p in ma_periods:
        col = f"_idx_ma{p}"
        df[col] = c.rolling(p, min_periods=p).mean()
        ma_cols.append(col)
    df["idx_multi_ma"] = df[ma_cols].mean(axis=1)
    df.drop(columns=ma_cols, inplace=True)

    # 趋势线相对多空线（正值=指数处于多头，负值=空头）
    df["idx_trend_vs_multi"] = df["idx_trend_line"] / df["idx_multi_ma"].replace(0, pd.NA) - 1

    feat_cols = [
        "idx_ret_5d",
        "idx_ret_20d",
        "idx_vs_ma20",
        "idx_vs_ma60",
        "idx_vol_ratio",
        "idx_trend_line",
        "idx_multi_ma",
        "idx_trend_vs_multi",
    ]

    df["date"] = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")
    return df.set_index("date")[feat_cols]


class ZhixingScanner(BaseScanner):
    """知行砖形图策略选股扫描器"""

    _strategy_name = "zhixing"

    def __init__(self, config: dict, scorer: BaseScorer = None):
        """
        Args:
            config: 策略配置字典（来自 config.yaml）
            scorer: 评分器实例；为 None 时自动判断：
                    - 若 config.scanner.ml_model_path 指向已存在的模型文件 → MLScorer
                    - 否则 → RuleBasedScorer
        """
        self.config = config
        self.scanner_cfg = config.get("scanner", {}) or {}
        # 兼容两种配置写法：
        #   1) 顶层 brick / trend_line / universe
        #   2) 指标参数平铺在 scanner 下（config/strategy/zhixing.yaml 用的是这种）
        self.brick_cfg = config.get("brick") or {
            "window": self.scanner_cfg.get("brick_window", 4),
            "threshold": self.scanner_cfg.get("brick_threshold", 4.0),
        }
        self.trend_cfg = config.get("trend_line") or {
            "ema_period": self.scanner_cfg.get("ema_period", 10),
            "ma_periods": self.scanner_cfg.get("ma_periods", [14, 28, 57, 114]),
        }

        if scorer is None:
            scorer = self._build_scorer()
        self.scorer = scorer
        self.universe_cfg = config.get("universe") or self.scanner_cfg.get("universe", {})
        # 市场择时（是否需要指数特征 + 回测时是否启用择时过滤）
        timing_cfg = config.get("market_timing") or {}
        self.index_code = timing_cfg.get("index_code", "000300.SH")
        self.market_timing_enabled = bool(timing_cfg.get("enabled", True))
        self._st_codes: set | None = None   # 延迟加载，首次过滤时初始化
        self._st_warned = False             # stock_basic 缺失只告警一次

    def _build_scorer(self) -> BaseScorer:
        """
        根据配置选择评分器（config["scorer"]["type"]）：
        - "rule"（默认）→ RuleBasedScorer
        - "ml"           → MLScorer，模型取自 scanner.ml_model_path；
                           文件缺失或加载失败时回退到规则评分器
        - 缺省时：scanner.ml_model_path 可读就用 MLScorer，否则 RuleBasedScorer
        """
        scorer_type = (self.config.get("scorer") or {}).get("type")
        ml_model_path = self.scanner_cfg.get("ml_model_path")

        if scorer_type == "rule":
            return RuleBasedScorer(weights=self.scanner_cfg.get("score_weights"))

        if scorer_type not in (None, "ml"):
            logger.warning(f"未知的 scorer.type={scorer_type!r}，按 rule 处理")
            return RuleBasedScorer(weights=self.scanner_cfg.get("score_weights"))

        if scorer_type == "ml" and not ml_model_path:
            logger.warning("scorer.type=ml 但未配置 scanner.ml_model_path，回退到规则评分器")
            return RuleBasedScorer(weights=self.scanner_cfg.get("score_weights"))

        if ml_model_path:
            model_path = Path(ml_model_path)
            if model_path.exists():
                try:
                    import joblib
                    model = joblib.load(str(model_path))
                    logger.info(f"使用 ML 评分器: {model_path}")
                    return MLScorer(model, feature_cols=FEATURE_COLS)
                except Exception as e:
                    logger.warning(f"ML 模型加载失败 ({e})，回退到规则评分器")
            else:
                logger.warning(f"ML 模型文件不存在: {model_path}，回退到规则评分器")

        return RuleBasedScorer(weights=self.scanner_cfg.get("score_weights"))

    # ------------------------------------------------------------------
    # BaseScanner 接口实现
    # ------------------------------------------------------------------

    def scan(self, start: str, end: str, data_repo: DataRepo) -> pd.DataFrame:
        """BaseScanner 接口实现"""
        return self.scan_signals(start, end, data_repo=data_repo)

    # ------------------------------------------------------------------
    # 指标计算
    # ------------------------------------------------------------------

    def compute_all_indicators(self, market_df: pd.DataFrame) -> pd.DataFrame:
        """
        对全市场数据批量计算指标（按股票逐只计算）

        Returns:
            新增指标列的 DataFrame
        """
        brick_window = self.brick_cfg.get("window", 4)
        brick_threshold = self.brick_cfg.get("threshold", 4.0)
        ema_period = self.trend_cfg.get("ema_period", 10)
        ma_periods = self.trend_cfg.get("ma_periods", [5, 10, 20, 60])

        logger.info(
            f"计算指标: 砖形图(window={brick_window}, threshold={brick_threshold}), "
            f"趋势线(EMA{ema_period}), 多空线(MA{ma_periods})"
        )

        # 分块拼接：逐块处理并释放，避免上万个小 DataFrame 同时驻留导致内存翻倍
        chunk_size = 500
        blocks: list[pd.DataFrame] = []
        buffer: list[pd.DataFrame] = []
        for code, g in market_df.groupby("code", sort=False):
            buffer.append(_process_one_stock(code, g, brick_window, brick_threshold,
                                             ema_period, ma_periods))
            if len(buffer) >= chunk_size:
                blocks.append(pd.concat(buffer, ignore_index=False))
                buffer.clear()
        if buffer:
            blocks.append(pd.concat(buffer, ignore_index=False))
            buffer.clear()

        logger.info("指标计算完成")
        if not blocks:
            return market_df
        if len(blocks) == 1:
            return blocks[0]
        result = pd.concat(blocks, ignore_index=False)
        del blocks
        return result

    # ------------------------------------------------------------------
    # 指数特征（市场环境）
    # ------------------------------------------------------------------

    def _load_index_features(
        self, data_repo: DataRepo, index_code: str = "000300.SH"
    ) -> pd.DataFrame:
        """
        从 DataRepo 加载指数数据，计算市场环境特征。
        结果以 date(str) 为索引，供 scan_signals() 合并到每日候选数据。
        """
        try:
            df = data_repo.get_index_history(index_code, "2000-01-01", "2099-12-31")
        except Exception as e:
            logger.warning(f"加载指数特征失败: {e}")
            return pd.DataFrame()

        if df.empty:
            logger.warning(f"index_history 中无 {index_code} 数据，市场特征将缺失")
            return pd.DataFrame()

        return compute_index_features(
            df,
            ema_period=self.trend_cfg.get("ema_period", 10),
            ma_periods=self.trend_cfg.get("ma_periods", [14, 28, 57, 114]),
        )

    def market_timing(
        self, data_repo: DataRepo, date: str, index_code: str = "000300.SH"
    ) -> float | None:
        """某日的市场择时值：指数趋势线相对多空线的偏离

        Args:
            date: 交易日 YYYY-MM-DD
            index_code: 指数代码，默认沪深 300

        Returns:
            偏离比率（-0.042 表示趋势线低于多空线 4.2%，即空头、不新开仓）；
            指数数据缺失或该日无特征时返回 None
        """
        feats = self._load_index_features(data_repo, index_code)
        if feats.empty or date not in feats.index:
            return None
        val = feats.loc[date, "idx_trend_vs_multi"]
        return None if pd.isna(val) else float(val)

    # ------------------------------------------------------------------
    # ST 股票名单
    # ------------------------------------------------------------------

    def _load_st_codes(self, data_repo: DataRepo) -> set:
        """
        从 DataRepo 获取股票列表，过滤 ST 名称。
        """
        try:
            stock_list = data_repo.get_stock_list()
            if stock_list.empty or "name" not in stock_list.columns:
                return set()
            return set(stock_list.loc[stock_list["name"].str.contains("ST", na=False), "code"].tolist())
        except Exception as e:
            logger.warning(f"ST名单加载失败: {e}")
            return set()

    # ------------------------------------------------------------------
    # 股票池过滤
    # ------------------------------------------------------------------

    def _apply_universe_filter(self, df: pd.DataFrame, data_repo: DataRepo = None) -> pd.DataFrame:
        """
        过滤不合规股票（低价、低流动性、排除板块、排除 ST）
        """
        min_price = self.universe_cfg.get("min_price", 2.0)
        min_amount = self.universe_cfg.get("min_amount_20d", 30_000_000)
        exclude_boards = set(self.universe_cfg.get("exclude_boards", ["star", "bj"]))

        # 最低股价
        df = df[df["close"] >= min_price].copy()

        # 排除板块
        if exclude_boards:
            board_mask = df["code"].apply(
                lambda c: classify_board(c) not in exclude_boards
            )
            df = df[board_mask]

        # 排除 ST / *ST 股票
        if self.universe_cfg.get("exclude_st", True):
            if self._st_codes is None:
                if data_repo is not None:
                    self._st_codes = self._load_st_codes(data_repo)
                else:
                    self._st_codes = set()
            if self._st_codes:
                before = len(df)
                df = df[~df["code"].isin(self._st_codes)]
                logger.info(f"排除 ST 股票: {before - len(df)} 只")
            elif not self._st_warned:
                self._st_warned = True
                logger.warning(
                    "exclude_st=true 但 stock_basic 为空，ST 过滤未生效；"
                    "请先运行 python scripts/fetch_data.py --stock-list"
                )

        # 20日均成交额
        # 注意单位：tushare 的 amount 是「千元」，配置里的 min_amount_20d 按「元」填写，
        # 这里统一换算成元再比较（例：3000万元/日 = 30_000_000）
        if "amount_ma20" in df.columns:
            df = df[df["amount_ma20"] * 1000 >= min_amount]
        elif "amount" in df.columns:
            df = df[df["amount"] * 1000 >= min_amount]

        return df

    # ------------------------------------------------------------------
    # 硬约束过滤
    # ------------------------------------------------------------------

    def _apply_hard_constraints(self, day_df: pd.DataFrame) -> pd.DataFrame:
        """
        应用硬约束，返回通过的股票子集
        """
        ratio = self.scanner_cfg.get("red_brick_ratio", 0.7)
        min_red_brick_len = self.scanner_cfg.get("min_red_brick_len", 0.0)

        required_cols = ["close", "multi_ma_line", "trend_line", "cc",
                         "red_brick_len", "prev_green_value"]
        missing = [c for c in required_cols if c not in day_df.columns]
        if missing:
            logger.warning(f"缺少列: {missing}，跳过该日")
            return pd.DataFrame()

        # 过滤 NaN（指标预热期或数据缺失）
        valid = day_df.dropna(subset=["multi_ma_line", "trend_line"])

        mask = (
            (valid["close"] > valid["multi_ma_line"]) &                        # 约束1
            (valid["trend_line"] > valid["multi_ma_line"]) &                   # 约束2
            valid["cc"] &                                                       # 约束3
            (valid["red_brick_len"] > valid["prev_green_value"] * ratio) &     # 约束4
            (valid["red_brick_len"] > min_red_brick_len)                       # 约束5
        )

        # 约束6：近30日最大成交量K线不是大阴线
        if "max_vol_30d_is_bearish" in valid.columns:
            mask = mask & (~valid["max_vol_30d_is_bearish"])

        # 约束7（可选）：当日涨幅上限过滤
        max_pct = self.scanner_cfg.get("max_pct_change", None)
        if max_pct is not None and "pct_change" in valid.columns:
            board_limit = valid["code"].apply(
                lambda c: max_pct + 3.0 if classify_board(c) in ("chinext", "star") else max_pct
            )
            mask = mask & (valid["pct_change"] < board_limit)

        return valid[mask].copy()

    # ------------------------------------------------------------------
    # 主流程
    # ------------------------------------------------------------------

    def scan_signals(
        self,
        start_date: str,
        end_date: str,
        data_repo: DataRepo = None,
        precomputed_df: pd.DataFrame = None,
        index_features: pd.DataFrame = None,
    ) -> pd.DataFrame:
        """
        扫描选股信号

        Args:
            start_date:      信号起始日期
            end_date:        信号结束日期
            data_repo:       数据仓库实例
            precomputed_df:  已计算好指标的 DataFrame（用于参数优化复用）
            index_features:  外部算好的指数特征（如「历史指数 + 盘中快照」），
                             传入时不再从 data_repo 加载

        Returns:
            signals DataFrame: date, code, score（与现有 signals.csv 格式兼容）
        """
        lookback = self.scanner_cfg.get("lookback_days", 120)

        # 1. 加载或使用预计算数据
        if precomputed_df is not None:
            indicator_df = precomputed_df
        else:
            actual_start = (pd.Timestamp(start_date) - pd.Timedelta(days=lookback)).strftime("%Y-%m-%d")
            market_df = data_repo.get_market_history(None, actual_start, end_date, adj=True)
            # market_df from DataRepo has date as column (not index), ensure datetime
            if "date" not in market_df.columns and market_df.index.name == "date":
                market_df = market_df.reset_index()
            market_df["date"] = pd.to_datetime(market_df["date"])
            indicator_df = self.compute_all_indicators(market_df)
            del market_df   # 指标算完即可释放原始行情，降低后续过滤/打分的峰值

        # 2. 过滤目标日期范围（去掉预热期）
        start_ts = pd.Timestamp(start_date)
        end_ts = pd.Timestamp(end_date)
        target = indicator_df[
            (indicator_df["date"] >= start_ts) & (indicator_df["date"] <= end_ts)
        ].copy()

        # 3. 应用股票池过滤
        target = self._apply_universe_filter(target, data_repo=data_repo)

        # 4. 加载指数特征并合并（确保训练/预测分布一致）
        if index_features is not None:
            index_feat = index_features
        elif data_repo is not None and self.market_timing_enabled:
            index_feat = self._load_index_features(data_repo, self.index_code)
        else:
            index_feat = pd.DataFrame()
        if not index_feat.empty:
            target["_date_str"] = target["date"].dt.strftime("%Y-%m-%d")
            target = target.merge(index_feat, left_on="_date_str", right_index=True, how="left")
            target.drop(columns=["_date_str"], inplace=True)

        # 5. 预建日期→数据字典，避免逐日全表布尔过滤
        top_n = self.scanner_cfg.get("top_n", 5)
        date_group_dict = dict(tuple(target.groupby("date")))
        trading_dates = sorted(date_group_dict.keys())
        all_signals = []

        for date in trading_dates:
            day_data = date_group_dict[date]

            # 硬约束
            passed = self._apply_hard_constraints(day_data)
            if passed.empty:
                continue

            # 软约束评分
            scored = self.scorer.score(passed)

            # 取 top_n
            top = scored.nlargest(top_n, "score")

            date_str = date.strftime("%Y-%m-%d")
            # 取当日指数趋势线 vs 多空线（所有行相同，取首行）
            idx_timing = float(top["idx_trend_vs_multi"].iloc[0]) if "idx_trend_vs_multi" in top.columns else None
            for _, row in top.iterrows():
                entry = {
                    "date": date_str,
                    "code": row["code"],
                    "score": round(float(row["score"]), 6),
                }
                if idx_timing is not None:
                    entry["idx_trend_vs_multi"] = round(idx_timing, 6)
                all_signals.append(entry)

        signal_df = pd.DataFrame(all_signals)
        if signal_df.empty:
            logger.warning("未生成任何信号！请检查数据或策略参数。")
        else:
            logger.info(
                f"信号生成完成: {len(signal_df)} 条，"
                f"覆盖 {signal_df['date'].nunique()} 个交易日，"
                f"{signal_df['code'].nunique()} 只股票"
            )
        return signal_df

    def scan_and_save(
        self,
        start_date: str,
        end_date: str,
        output_path: str,
        data_repo: DataRepo = None,
        precomputed_df: pd.DataFrame = None,
    ) -> pd.DataFrame:
        """扫描信号并保存到 CSV"""
        signals = self.scan_signals(start_date, end_date, data_repo=data_repo, precomputed_df=precomputed_df)
        if not signals.empty:
            Path(output_path).parent.mkdir(parents=True, exist_ok=True)
            signals.to_csv(output_path, index=False)
            logger.info(f"信号已保存: {output_path}")
        return signals
