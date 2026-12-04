import json
import threading
from contextlib import contextmanager
from http.server import ThreadingHTTPServer
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from a_ai_evaluation import (
    DatasetSnapshot,
    EvaluationCase,
    ModelResponse,
    register_dataset,
    run_registered_benchmark,
)
from a_ai_evaluation.http_api import make_dashboard_handler, serve_dashboard


class FakeAdapter:
    def __init__(self, model, output, latency):
        self.provider = "fake"
        self.model = model
        self.output = output
        self.latency = latency

    def generate(self, case):
        return ModelResponse(
            text=self.output,
            model=self.model,
            provider=self.provider,
            latency_ms=self.latency,
            input_tokens=1,
            output_tokens=1,
        )


@contextmanager
def _api(registry, store):
    server = ThreadingHTTPServer(
        ("127.0.0.1", 0), make_dashboard_handler(registry, store)
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def _seed(tmp_path):
    registry, store = tmp_path / "datasets", tmp_path / "experiments"
    register_dataset(
        DatasetSnapshot(
            cases=(
                EvaluationCase("one", "prompt", "yes"),
                EvaluationCase("two", "prompt", "yes"),
            ),
            dataset_id="http-data",
            version="v1",
        ),
        registry,
    )
    run_registered_benchmark(
        [
            FakeAdapter("baseline", "yes", 5),
            FakeAdapter("candidate", "no", 10),
        ],
        "http-data",
        "v1",
        registry,
        store,
        experiment_ids={
            "fake/baseline": "baseline",
            "fake/candidate": "candidate",
        },
    )
    return registry, store


def _get(base, path):
    with urlopen(f"{base}{path}") as response:
        return response.status, json.loads(response.read())


def test_http_api_serves_overview_dataset_and_experiment_lists(tmp_path):
    registry, store = _seed(tmp_path)
    with _api(registry, store) as base:
        status, health = _get(base, "/healthz")
        assert status == 200
        assert health == {"status": "ok", "api_version": "1"}

        status, overview = _get(base, "/api/v1/overview")
        assert status == 200
        assert overview["experiment_count"] == 2
        assert overview["dataset_count"] == 1

        status, datasets = _get(base, "/api/v1/datasets")
        assert status == 200
        assert datasets["datasets"][0]["dataset_id"] == "http-data"

        status, experiments = _get(base, "/api/v1/experiments")
        assert status == 200
        assert len(experiments["experiments"]) == 2


def test_http_api_exposes_compare_rank_and_regression(tmp_path):
    registry, store = _seed(tmp_path)
    with _api(registry, store) as base:
        status, comparison = _get(base, "/api/v1/compare?ids=baseline,candidate")
        assert status == 200
        assert comparison["report_type"] == "historical_experiment_comparison"

        status, ranking = _get(base, "/api/v1/rank?ids=baseline,candidate")
        assert status == 200
        assert ranking["report_type"] == "historical_experiment_ranking"

        status, regression = _get(
            base,
            "/api/v1/regression?baseline_id=baseline&candidate_id=candidate",
        )
        assert status == 200
        assert regression["regressed"] is True


def test_http_api_returns_safe_client_errors_and_is_read_only(tmp_path):
    registry, store = _seed(tmp_path)
    with _api(registry, store) as base:
        with pytest.raises(HTTPError) as missing:
            urlopen(f"{base}/api/v1/compare?ids=baseline")
        assert missing.value.code == 400
        assert json.loads(missing.value.read())["error"] == "invalid_request"

        with pytest.raises(HTTPError) as unknown:
            urlopen(f"{base}/api/v1/unknown")
        assert unknown.value.code == 404

        request = Request(f"{base}/api/v1/overview", method="POST")
        with pytest.raises(HTTPError) as forbidden:
            urlopen(request)
        assert forbidden.value.code == 405
        assert json.loads(forbidden.value.read())["error"] == "method_not_allowed"


def test_http_api_supports_empty_workspace(tmp_path):
    with _api(tmp_path / "datasets", tmp_path / "experiments") as base:
        status, overview = _get(base, "/api/v1/overview")
        assert status == 200
        assert overview["experiment_count"] == 0
        assert overview["latest_experiment"] is None


def test_dashboard_server_refuses_non_loopback_binding(tmp_path):
    with pytest.raises(ValueError, match="loopback"):
        serve_dashboard(
            tmp_path / "datasets",
            tmp_path / "experiments",
            host="0.0.0.0",
            port=8765,
        )
