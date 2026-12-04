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



def test_experiments_save_command_reads_report_and_metadata(tmp_path, capsys):
    report_path = tmp_path / "report.json"
    report_path.write_text(json.dumps(_report("model-save", 12.0)), encoding="utf-8")
    store = tmp_path / "store"

    assert main([
        "experiments", "--store", str(store), "save", str(report_path),
        "--id", "saved-run", "--metadata", '{"git_revision":"abc123"}',
    ]) == 0
    assert "Saved experiment: saved-run" in capsys.readouterr().out

    from a_ai_evaluation.experiments import load_experiment

    record = load_experiment("saved-run", store)
    assert record["report"]["results"][0]["model"] == "model-save"
    assert record["metadata"] == {"git_revision": "abc123"}


def test_experiments_save_command_generates_id_when_omitted(tmp_path, capsys):
    report_path = tmp_path / "report.json"
    report_path.write_text(json.dumps(_report("model-auto", 9.0)), encoding="utf-8")

    assert main(["experiments", "--store", str(tmp_path / "store"), "save", str(report_path)]) == 0
    output = capsys.readouterr().out
    assert output.startswith("Saved experiment: ")
    experiment_id = output.splitlines()[0].split(": ", 1)[1]
    assert len(experiment_id) == 32


def test_experiments_save_command_rejects_non_object_metadata(tmp_path):
    import pytest

    report_path = tmp_path / "report.json"
    report_path.write_text(json.dumps(_report("model-save", 12.0)), encoding="utf-8")

    with pytest.raises(SystemExit) as error:
        main([
            "experiments", "--store", str(tmp_path / "store"), "save",
            str(report_path), "--metadata", '["not", "an", "object"]',
        ])
    assert error.value.code == 2



def test_experiments_save_rejects_non_standard_json_constants(tmp_path):
    import pytest

    report_path = tmp_path / "report.json"
    report_path.write_text('{"schema_version":"1.0","invalid":NaN}', encoding="utf-8")

    with pytest.raises(SystemExit) as error:
        main(["experiments", "--store", str(tmp_path / "store"), "save", str(report_path)])
    assert error.value.code == 2


def test_experiments_save_rejects_duplicate_json_keys(tmp_path):
    import pytest

    report_path = tmp_path / "report.json"
    report_path.write_text(
        '{"schema_version":"1.0","schema_version":"2.0"}',
        encoding="utf-8",
    )

    with pytest.raises(SystemExit) as error:
        main(["experiments", "--store", str(tmp_path / "store"), "save", str(report_path)])
    assert error.value.code == 2


def test_experiments_save_rejects_non_object_report(tmp_path):
    import pytest

    report_path = tmp_path / "report.json"
    report_path.write_text('[{"case_id":"one"}]', encoding="utf-8")

    with pytest.raises(SystemExit) as error:
        main(["experiments", "--store", str(tmp_path / "store"), "save", str(report_path)])
    assert error.value.code == 2


def test_experiments_save_reports_duplicate_id_without_traceback(tmp_path, capsys):
    import pytest

    report_path = tmp_path / "report.json"
    report_path.write_text(json.dumps(_report("model-save", 12.0)), encoding="utf-8")
    store = tmp_path / "store"
    save_experiment(_report("model-save", 12.0), store, experiment_id="existing")

    with pytest.raises(SystemExit) as error:
        main([
            "experiments", "--store", str(store), "save", str(report_path),
            "--id", "existing",
        ])
    assert error.value.code == 2
    assert "already exists" in capsys.readouterr().err
