import pytest
import json
from pathlib import Path
from stockz.research.experiment import ExperimentTracker, RunContext


def test_new_run_creates_directory(tmp_path):
    tracker = ExperimentTracker("zhixing", base_dir=str(tmp_path))
    ctx = tracker.new_run({"test": True}, tag="v1.0")
    assert ctx.run_dir.exists()
    assert (ctx.run_dir / "config_snapshot.yaml").exists()
    assert (ctx.run_dir / "notes.md").exists()


def test_version_increments(tmp_path):
    tracker = ExperimentTracker("zhixing", base_dir=str(tmp_path))
    ctx1 = tracker.new_run({"a": 1})
    ctx2 = tracker.new_run({"b": 2})
    assert ctx1.version != ctx2.version
    assert ctx2.version.endswith("_002")


def test_save_signals(tmp_path):
    import pandas as pd
    tracker = ExperimentTracker("zhixing", base_dir=str(tmp_path))
    ctx = tracker.new_run({})
    signals = pd.DataFrame({"date": ["2024-01-01"], "code": ["000001.SZ"], "score": [0.8]})
    ctx.save_signals(signals)
    assert (ctx.run_dir / "signals.csv").exists()


def test_list_runs(tmp_path):
    tracker = ExperimentTracker("zhixing", base_dir=str(tmp_path))
    ctx = tracker.new_run({"x": 1})
    # Simulate saving metrics
    metrics = {"version": ctx.version, "sharpe_ratio": 1.5, "total_return": 0.2}
    (ctx.run_dir / "metrics.json").write_text(json.dumps(metrics))

    df = tracker.list_runs()
    assert len(df) == 1
    assert df.iloc[0]["sharpe_ratio"] == 1.5


def test_best(tmp_path):
    tracker = ExperimentTracker("zhixing", base_dir=str(tmp_path))
    for sharpe in [1.0, 2.5, 1.8]:
        ctx = tracker.new_run({})
        (ctx.run_dir / "metrics.json").write_text(
            json.dumps({"version": ctx.version, "sharpe_ratio": sharpe}))

    best = tracker.best("sharpe_ratio")
    assert "002" in best  # second run has highest sharpe
