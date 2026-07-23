"""实验版本追踪"""
import json
import shutil
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Optional

import pandas as pd
import yaml

from stockz.utils.logger import get_logger

logger = get_logger(__name__)


class RunContext:
    """单次运行上下文"""

    def __init__(self, run_dir: Path, strategy_name: str, tag: str = None):
        self._run_dir = run_dir
        self._strategy_name = strategy_name
        self._tag = tag

    @property
    def run_dir(self) -> Path:
        return self._run_dir

    @property
    def version(self) -> str:
        return self._run_dir.name

    def save_result(self, result) -> None:
        """保存 BacktestResult"""
        metrics = {
            "version": self.version,
            "strategy": self._strategy_name,
            "timestamp": datetime.now().isoformat(timespec="seconds"),
        }
        if self._tag:
            metrics["tag"] = self._tag
        metrics.update(result.metrics)

        (self._run_dir / "metrics.json").write_text(
            json.dumps(metrics, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
        )

        if result.report_path and Path(result.report_path).exists():
            shutil.copy2(result.report_path, self._run_dir / "report.html")

    def save_signals(self, signals: pd.DataFrame) -> None:
        if signals is not None and not signals.empty:
            signals.to_csv(self._run_dir / "signals.csv", index=False)

    def save_config(self, config: dict) -> None:
        (self._run_dir / "config_snapshot.yaml").write_text(
            yaml.dump(config, allow_unicode=True, default_flow_style=False), encoding="utf-8"
        )

    def add_note(self, text: str) -> None:
        notes_path = self._run_dir / "notes.md"
        with open(notes_path, "a", encoding="utf-8") as f:
            f.write(f"\n{text}\n")

    def tag(self, label: str) -> None:
        self._tag = label
        # Update metrics.json if exists
        metrics_path = self._run_dir / "metrics.json"
        if metrics_path.exists():
            m = json.loads(metrics_path.read_text(encoding="utf-8"))
            m["tag"] = label
            metrics_path.write_text(json.dumps(m, ensure_ascii=False, indent=2, default=str), encoding="utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass


class ExperimentTracker:
    """策略实验版本管理器"""

    def __init__(self, strategy_name: str = "default", base_dir: str = None):
        if base_dir is None:
            from stockz.utils.config import get_project_root
            base_dir = str(get_project_root() / "experiments")
        self._strategy_name = strategy_name
        self._base_dir = Path(base_dir)
        self._strategy_dir = self._base_dir / strategy_name
        self._strategy_dir.mkdir(parents=True, exist_ok=True)

    def _next_version(self) -> str:
        today = datetime.now().strftime("%Y%m%d")
        prefix = f"v{today}_"
        existing = [d.name for d in self._strategy_dir.iterdir()
                    if d.is_dir() and d.name.startswith(prefix)]
        seq = len(existing) + 1
        return f"{prefix}{seq:03d}"

    def new_run(self, config: dict, tag: str = None) -> RunContext:
        """创建新实验运行"""
        version = self._next_version()
        run_dir = self._strategy_dir / version
        run_dir.mkdir(parents=True, exist_ok=True)

        ctx = RunContext(run_dir, self._strategy_name, tag=tag)
        ctx.save_config(config)

        # Initial notes
        notes_path = run_dir / "notes.md"
        tag_line = f"**Tag**: {tag}\n\n" if tag else ""
        notes_path.write_text(
            f"# {version} 分析笔记\n\n{tag_line}", encoding="utf-8"
        )
        return ctx

    def list_runs(self) -> pd.DataFrame:
        """列出所有历史版本"""
        rows = []
        for d in sorted(self._strategy_dir.iterdir()):
            if not d.is_dir() or d.name.startswith("."):
                continue
            metrics_path = d / "metrics.json"
            if metrics_path.exists():
                try:
                    m = json.loads(metrics_path.read_text(encoding="utf-8"))
                    rows.append({
                        "version": d.name,
                        "tag": m.get("tag", ""),
                        "timestamp": m.get("timestamp", ""),
                        "sharpe_ratio": m.get("sharpe_ratio"),
                        "total_return": m.get("total_return"),
                        "max_drawdown": m.get("max_drawdown"),
                        "win_rate": m.get("win_rate"),
                        "total_trades": m.get("total_trades"),
                    })
                except Exception:
                    rows.append({"version": d.name})
            else:
                rows.append({"version": d.name})
        return pd.DataFrame(rows)

    def compare(self, run_ids: list[str]) -> pd.DataFrame:
        """多实验指标对比"""
        rows = []
        for rid in run_ids:
            p = self._strategy_dir / rid / "metrics.json"
            if p.exists():
                rows.append(json.loads(p.read_text(encoding="utf-8")))
        return pd.DataFrame(rows)

    def best(self, metric: str = "sharpe_ratio") -> Optional[str]:
        """返回指定指标最优的版本号"""
        df = self.list_runs()
        if metric not in df.columns or df[metric].dropna().empty:
            return None
        idx = df[metric].idxmax()
        return df.loc[idx, "version"]
