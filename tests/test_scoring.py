from a_ai_evaluation.models import EvaluationCase, ModelResponse
from a_ai_evaluation.scoring import exact_match, non_empty


def test_exact_match_normalizes_case_and_whitespace():
    case = EvaluationCase("one", "prompt", expected="Hello  world")
    response = ModelResponse(" hello\nWORLD ", "test", "fake", 1.0)
    assert exact_match(case, response)


def test_exact_match_without_expected_is_false():
    case = EvaluationCase("one", "prompt")
    response = ModelResponse("answer", "test", "fake", 1.0)
    assert not exact_match(case, response)


def test_non_empty_rejects_whitespace():
    case = EvaluationCase("one", "prompt")
    response = ModelResponse("  ", "test", "fake", 1.0)
    assert not non_empty(case, response)
