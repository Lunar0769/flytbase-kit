from pathlib import Path

from data.gen import generate_all
from eval.experiments import run_experiments
from eval.run import evaluate_all


def test_eval_harness_runs_all_and_writes_markdown(tmp_path: Path) -> None:
    scen_dir = tmp_path / "scenarios"
    out_dir = tmp_path / "results"
    generate_all(scen_dir)

    report = evaluate_all(scenarios_dir=scen_dir, output_dir=out_dir)
    assert len(report["rows"]) >= 10
    assert report["summary"]["alert_recall"] >= 0.9
    assert report["summary"]["benign_high_fp"] == 0
    assert report["summary"]["visit_accuracy"] >= 0.9
    assert report["summary"]["query_recall_at_k"] >= 0.9
    assert Path(report["saved_path"]).exists()
    md = Path(report["saved_path"]).read_text(encoding="utf-8")
    assert "held_out_night_yard" in md


def test_experiments_produce_comparative_metrics(tmp_path: Path) -> None:
    scen_dir = tmp_path / "scenarios"
    generate_all(scen_dir)

    exp_rows = run_experiments(scenarios_dir=scen_dir)
    ids = {r["id"] for r in exp_rows}
    assert ids == {"E1", "E2", "E3"}

    e1 = next(r for r in exp_rows if r["id"] == "E1")
    assert e1["after_val"] >= e1["before_val"]

    e3 = next(r for r in exp_rows if r["id"] == "E3")
    # Context modifiers reduce benign high-severity false positives vs naive rules-only
    assert e3["after_val"] <= e3["before_val"]
