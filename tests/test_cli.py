import json

from a_ai_evaluation.cli import main
from a_ai_evaluation.experiments import save_experiment


def _report(model, latency, pass_rate=1.0):
    return {
        "schema_version": "1.0",
        "summary": {
            "total": 1,
            "passed": int(pass_rate == 1.0),
            "pass_rate": pass_rate,
            "mean_score": pass_rate,
            "mean_latency_ms": latency,
            "input_tokens_total": None,
            "output_tokens_total": None,
            "estimated_cost_total": None,
        },
        "results": [{
            "case_id": "case-1",
            "provider": "test",
            "model": model,
            "latency_ms": latency,
        }],
        "dataset": {
            "dataset_id": "cli-test",
            "version": "1",
            "fingerprint": "same-content",
            "case_count": 1,
        },
    }


def test_legacy_dataset_validation_invocation_is_preserved(tmp_path, capsys):
    dataset = tmp_path / "dataset.json"
    dataset.write_text(json.dumps([{"case_id": "one", "prompt": "hello"}]), encoding="utf-8")

    assert main([str(dataset)]) == 0
    assert "Valid dataset: 1 case(s)" in capsys.readouterr().out


def test_experiments_list_and_show_commands(tmp_path, capsys):
    save_experiment(_report("model-a", 10.0), tmp_path, experiment_id="run-a")

    assert main(["experiments", "--store", str(tmp_path), "list"]) == 0
    assert "run-a" in capsys.readouterr().out

    assert main(["experiments", "--store", str(tmp_path), "show", "run-a"]) == 0
    shown = json.loads(capsys.readouterr().out)
    assert shown["experiment_id"] == "run-a"


def test_experiments_compare_and_rank_commands(tmp_path, capsys):
    save_experiment(_report("model-a", 20.0, 0.8), tmp_path, experiment_id="run-a")
    save_experiment(_report("model-b", 10.0, 1.0), tmp_path, experiment_id="run-b")

    assert main([
        "experiments", "--store", str(tmp_path), "compare", "run-a", "run-b"
    ]) == 0
    compared = json.loads(capsys.readouterr().out)
    assert compared["report_type"] == "historical_experiment_comparison"

    assert main([
        "experiments", "--store", str(tmp_path), "rank", "run-a", "run-b"
    ]) == 0
    ranked = json.loads(capsys.readouterr().out)
    assert ranked["report_type"] == "historical_experiment_ranking"
    assert ranked["ranking"][0]["experiment_id"] == "run-b"


def test_experiments_list_handles_empty_store(tmp_path, capsys):
    assert main(["experiments", "--store", str(tmp_path), "list"]) == 0
    assert capsys.readouterr().out.strip() == "No experiments found."
