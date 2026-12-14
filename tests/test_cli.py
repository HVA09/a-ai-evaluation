import hashlib
import json

from a_ai_evaluation.cli import main
from a_ai_evaluation.experiments import load_experiment, save_experiment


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



def test_experiments_export_and_import_cli(tmp_path, capsys):
    report_path = tmp_path / "report.json"
    report_path.write_text(json.dumps(_report("model-cli", 15.0)), encoding="utf-8")
    source = tmp_path / "source"
    target = tmp_path / "target"

    assert main([
        "experiments", "--store", str(source), "save", str(report_path), "--id", "cli-run"
    ]) == 0
    bundle = tmp_path / "portable.json"
    assert main([
        "experiments", "--store", str(source), "export", "cli-run", "--output", str(bundle)
    ]) == 0
    assert "Exported 1 experiment" in capsys.readouterr().out

    assert main([
        "experiments", "--store", str(target), "import", str(bundle)
    ]) == 0
    assert load_experiment("cli-run", target)["report"] == _report("model-cli", 15.0)
    assert "Imported 1 experiment" in capsys.readouterr().out


def test_experiments_import_cli_reports_existing_id(tmp_path, capsys):
    import pytest

    from a_ai_evaluation.experiments import export_experiments

    source = tmp_path / "source"
    target = tmp_path / "target"
    save_experiment(_report("model-cli", 15.0), source, experiment_id="same-id")
    bundle = tmp_path / "portable.json"
    export_experiments(["same-id"], source, bundle)
    save_experiment(_report("different", 12.0), target, experiment_id="same-id")

    with pytest.raises(SystemExit) as error:
        main(["experiments", "--store", str(target), "import", str(bundle)])
    assert error.value.code == 2
    assert "already exists during import" in capsys.readouterr().err



def test_dataset_registry_cli_register_list_show_and_diff(tmp_path, capsys):
    dataset_file = tmp_path / "dataset.json"
    dataset_file.write_text(json.dumps({
        "schema_version": "1.0",
        "dataset_id": "support",
        "version": "1.0",
        "cases": [{"case_id": "greeting", "prompt": "Say hello"}],
    }), encoding="utf-8")
    store = tmp_path / "registry"

    assert main([
        "datasets", "--store", str(store), "register", str(dataset_file)
    ]) == 0
    assert '"version": "1.0"' in capsys.readouterr().out

    dataset_file.write_text(json.dumps({
        "schema_version": "1.0",
        "dataset_id": "support",
        "version": "2.0",
        "cases": [
            {"case_id": "greeting", "prompt": "Say hello"},
            {"case_id": "farewell", "prompt": "Say goodbye"},
        ],
    }), encoding="utf-8")
    assert main([
        "datasets", "--store", str(store), "register", str(dataset_file)
    ]) == 0
    capsys.readouterr()

    assert main(["datasets", "--store", str(store), "list"]) == 0
    assert '"version": "2.0"' in capsys.readouterr().out
    assert main(["datasets", "--store", str(store), "show", "support", "1.0"]) == 0
    assert '"case_id": "greeting"' in capsys.readouterr().out
    assert main([
        "datasets", "--store", str(store), "diff", "support", "1.0", "2.0"
    ]) == 0
    assert '"farewell"' in capsys.readouterr().out


def test_dataset_registry_cli_reports_duplicate_version(tmp_path, capsys):
    import pytest

    dataset_file = tmp_path / "dataset.json"
    dataset_file.write_text(json.dumps({
        "schema_version": "1.0",
        "dataset_id": "support",
        "version": "1.0",
        "cases": [{"case_id": "greeting", "prompt": "Say hello"}],
    }), encoding="utf-8")
    store = tmp_path / "registry"
    main(["datasets", "--store", str(store), "register", str(dataset_file)])
    capsys.readouterr()

    with pytest.raises(SystemExit) as error:
        main(["datasets", "--store", str(store), "register", str(dataset_file)])
    assert error.value.code == 2
    assert "already registered" in capsys.readouterr().err


def test_dashboard_cli_dispatches_to_local_http_server(monkeypatch, tmp_path):
    from a_ai_evaluation import http_api

    calls = {}

    def fake_serve(registry_dir, experiment_store, *, host, port):
        calls.update(
            registry_dir=registry_dir,
            experiment_store=experiment_store,
            host=host,
            port=port,
        )

    monkeypatch.setattr(http_api, "serve_dashboard", fake_serve)
    assert main([
        "dashboard",
        "--host",
        "127.0.0.1",
        "--port",
        "9000",
        "--datasets-store",
        str(tmp_path / "datasets"),
        "--experiments-store",
        str(tmp_path / "experiments"),
    ]) == 0
    assert calls == {
        "registry_dir": tmp_path / "datasets",
        "experiment_store": tmp_path / "experiments",
        "host": "127.0.0.1",
        "port": 9000,
    }



def test_credential_restore_cli_requires_and_passes_trusted_digest(tmp_path, capsys):
    import pytest

    from a_ai_evaluation._recovery import _transaction_marker

    store = tmp_path / "keys.json"
    store.write_text("{}", encoding="utf-8")
    marker = _transaction_marker(store)
    marker.write_text(json.dumps({
        "version": 1,
        "transaction_id": "a" * 32,
        "store": "api-key",
        "event_type": "api_key.revoked",
    }) + "\\n", encoding="utf-8")
    backup = tmp_path / "backup.json"
    backup.write_text(json.dumps({"schema_version": "1.0", "keys": []}) + "\\n", encoding="utf-8")
    audit = tmp_path / "audit.jsonl"
    base_args = [
        "credential-recovery", "restore",
        "--store", str(store),
        "--kind", "api-key",
        "--backup", str(backup),
        "--audit-store", str(audit),
        "--expected-transaction-id", "a" * 32,
        "--actor", "operator",
        "--confirm-restore",
    ]

    with pytest.raises(SystemExit) as missing:
        main(base_args)
    assert missing.value.code == 2
    assert marker.exists()
    assert store.read_text(encoding="utf-8") == "{}"
    assert not audit.exists()

    digest = hashlib.sha256(backup.read_bytes()).hexdigest()
    assert main(base_args + ["--expected-backup-sha256", digest]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "restored"
    assert not marker.exists()
