import math

import pytest

from a_ai_evaluation.models import EvaluationCase, EvaluationResult, ModelResponse


@pytest.mark.parametrize("latency", [-0.1, math.inf, math.nan])
def test_model_response_rejects_invalid_latency(latency):
    with pytest.raises(ValueError, match="latency_ms"):
        ModelResponse("ok", "model-v1", "provider", latency)


@pytest.mark.parametrize("tokens", [-1, 1.5, True])
def test_model_response_rejects_invalid_token_counts(tokens):
    with pytest.raises((TypeError, ValueError), match="input_tokens"):
        ModelResponse("ok", "model-v1", "provider", 1.0, input_tokens=tokens)


def test_model_response_rejects_negative_estimated_cost():
    with pytest.raises(ValueError, match="estimated_cost"):
        ModelResponse("ok", "model-v1", "provider", 1.0, estimated_cost=-0.01)


@pytest.mark.parametrize("score", [-0.01, 1.01, math.inf, math.nan])
def test_evaluation_result_rejects_invalid_score(score):
    with pytest.raises(ValueError, match="score"):
        EvaluationResult("case-1", "provider", "model-v1", False, score, "", 0.0, {})


def test_evaluation_result_rejects_non_boolean_check_values():
    with pytest.raises(ValueError, match="booleans"):
        EvaluationResult("case-1", "provider", "model-v1", False, 0.0, "", 0.0, {"ok": 1})


@pytest.mark.parametrize(
    ("case_id", "prompt"),
    [(None, "prompt"), ("case-1", None), ("", "prompt"), ("case-1", "  ")],
)
def test_evaluation_case_rejects_invalid_identifiers_and_prompts(case_id, prompt):
    with pytest.raises((TypeError, ValueError)):
        EvaluationCase(case_id, prompt)


def test_model_response_rejects_non_string_text_and_empty_provider():
    with pytest.raises(TypeError, match="text"):
        ModelResponse(None, "model-v1", "provider", 1.0)
    with pytest.raises(ValueError, match="provider"):
        ModelResponse("ok", "model-v1", "  ", 1.0)


def test_evaluation_result_rejects_negative_or_non_finite_metrics():
    for metric_value in (-1, math.inf, math.nan):
        with pytest.raises(ValueError, match="estimated_cost"):
            EvaluationResult(
                "case-1", "provider", "model-v1", False, 0.0, "", 0.0, {},
                {"estimated_cost": metric_value},
            )


def test_evaluation_result_rejects_non_integer_token_metrics():
    with pytest.raises(TypeError, match="input_tokens"):
        EvaluationResult(
            "case-1", "provider", "model-v1", False, 0.0, "", 0.0, {},
            {"input_tokens": 1.5},
        )


def test_evaluation_result_rejects_non_boolean_passed():
    with pytest.raises(TypeError, match="passed"):
        EvaluationResult("case-1", "provider", "model-v1", 1, 0.0, "", 0.0, {})
