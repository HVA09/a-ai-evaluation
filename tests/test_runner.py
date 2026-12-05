from a_ai_evaluation.models import EvaluationCase, ModelResponse
from a_ai_evaluation.runner import EvaluationRunner


class FakeAdapter:
    provider = "fake"
    model = "fake-v1"

    def generate(self, case):
        return ModelResponse(case.expected or "ok", self.model, self.provider, 12.5, 3, 2, 0.001)


class BrokenAdapter(FakeAdapter):
    def generate(self, case):
        raise TimeoutError("simulated timeout")


class RecordingAdapter(FakeAdapter):
    def __init__(self):
        self.case_ids = []

    def generate(self, case):
        self.case_ids.append(case.case_id)
        return super().generate(case)


def test_runner_records_pass_and_usage_metadata():
    result = EvaluationRunner().run_case(FakeAdapter(), EvaluationCase("a", "prompt", "ok"))
    assert result.passed
    assert result.score == 1.0
    assert result.metrics["input_tokens"] == 3


def test_runner_turns_adapter_exception_into_failed_result():
    result = EvaluationRunner().run_case(BrokenAdapter(), EvaluationCase("b", "prompt", "ok"))
    assert not result.passed
    assert result.error == "TimeoutError: simulated timeout"


def test_runner_accepts_empty_check_mapping_to_disable_scoring_checks():
    result = EvaluationRunner(checks={}).run_case(
        FakeAdapter(), EvaluationCase("no-checks", "prompt")
    )

    assert result.passed
    assert result.score == 1.0
    assert result.checks == {}


def test_runner_processes_cases_in_input_order():
    adapter = RecordingAdapter()
    cases = [
        EvaluationCase("first", "first prompt"),
        EvaluationCase("second", "second prompt"),
        EvaluationCase("third", "third prompt"),
    ]

    results = EvaluationRunner().run(adapter, cases)

    assert adapter.case_ids == ["first", "second", "third"]
    assert [result.case_id for result in results] == adapter.case_ids
