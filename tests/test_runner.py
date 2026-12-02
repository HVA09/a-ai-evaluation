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


def test_runner_records_pass_and_usage_metadata():
    result = EvaluationRunner().run_case(FakeAdapter(), EvaluationCase("a", "prompt", "ok"))
    assert result.passed
    assert result.score == 1.0
    assert result.metrics["input_tokens"] == 3


def test_runner_turns_adapter_exception_into_failed_result():
    result = EvaluationRunner().run_case(BrokenAdapter(), EvaluationCase("b", "prompt", "ok"))
    assert not result.passed
    assert result.error == "TimeoutError: simulated timeout"
