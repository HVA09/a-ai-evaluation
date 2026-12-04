from a_ai_evaluation.benchmark import run_benchmark
from a_ai_evaluation.models import EvaluationCase, EvaluationResult, ModelResponse
from a_ai_evaluation.reporting import build_comparison_report, write_comparison_report


class StaticAdapter:
    def __init__(self, provider, model, output, latency):
        self.provider = provider
        self.model = model
        self.output = output
        self.latency = latency

    def generate(self, case):
        return ModelResponse(self.output, self.model, self.provider, self.latency)


def _result(case_id, passed, latency, metrics=None):
    return EvaluationResult(
        case_id, "test", "model", passed, float(passed), "ok", latency, {},
        metrics or {},
    )


def test_benchmark_runs_same_cases_for_each_adapter_in_order():
    cases = [EvaluationCase("one", "prompt 1", "ok"), EvaluationCase("two", "prompt 2", "ok")]
    adapters = [
        StaticAdapter("provider-a", "model-a", "ok", 10.0),
        StaticAdapter("provider-b", "model-b", "", 20.0),
    ]

    results = run_benchmark(adapters, cases)

    assert list(results) == ["provider-a/model-a", "provider-b/model-b"]
    assert [result.case_id for result in results["provider-a/model-a"]] == ["one", "two"]
    assert all(result.passed for result in results["provider-a/model-a"])
    assert not any(result.passed for result in results["provider-b/model-b"])


def test_benchmark_rejects_empty_inputs_and_duplicate_identities_or_cases():
    cases = [EvaluationCase("one", "prompt")]
    adapter = StaticAdapter("provider", "model", "ok", 1.0)

    for adapters, selected_cases in [([], cases), ([adapter], [])]:
        try:
            run_benchmark(adapters, selected_cases)
        except ValueError:
            pass
        else:
            raise AssertionError("expected ValueError")

    try:
        run_benchmark([adapter, adapter], cases)
    except ValueError as exc:
        assert "identities" in str(exc)
    else:
        raise AssertionError("expected duplicate adapter identity to fail")

    duplicate_cases = [EvaluationCase("same", "a"), EvaluationCase("same", "b")]
    try:
        run_benchmark([adapter], duplicate_cases)
    except ValueError as exc:
        assert "case IDs" in str(exc)
    else:
        raise AssertionError("expected duplicate case IDs to fail")


def test_comparison_report_requires_identical_case_order_and_reports_latency_percentiles():
    results = {
        "fast": [_result("a", True, 5), _result("b", False, 10)],
        "slow": [_result("a", True, 20), _result("b", True, 30)],
    }

    report = build_comparison_report(results)

    assert report["report_type"] == "benchmark_comparison"
    assert report["case_ids"] == ["a", "b"]
    assert [item["case_id"] for item in report["case_comparisons"]] == ["a", "b"]
    assert report["case_comparisons"][0]["adapters"]["fast"]["passed"] is True
    assert report["case_comparisons"][1]["adapters"]["fast"]["passed"] is False
    fast = report["reports"]["fast"]["summary"]
    assert fast["pass_rate"] == 0.5
    assert fast["mean_score"] == 0.5
    assert fast["latency_p50_ms"] == 5
    assert fast["latency_p95_ms"] == 10

    try:
        build_comparison_report({"a": results["fast"], "b": list(reversed(results["slow"]))})
    except ValueError as exc:
        assert "same cases" in str(exc)
    else:
        raise AssertionError("expected misaligned cases to fail")


def test_comparison_report_preserves_unknown_cost_and_usage(tmp_path):
    results = {"model": [_result("a", True, 2, {"input_tokens": None})]}

    report = build_comparison_report(results)
    summary = report["reports"]["model"]["summary"]
    assert summary["input_tokens_total"] is None
    assert summary["estimated_cost_total"] is None

    path = write_comparison_report(results, tmp_path / "comparison.json")
    assert path.exists()
    assert '"report_type": "benchmark_comparison"' in path.read_text()
