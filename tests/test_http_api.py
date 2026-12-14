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
from a_ai_evaluation.api_keys import create_api_key
from a_ai_evaluation.http_api import (
    TOKEN_ENV,
    TOKEN_FILE_ENV,
    InMemoryRateLimiter,
    load_api_token,
    make_dashboard_handler,
    serve_dashboard,
)
from a_ai_evaluation.sessions import create_session

TEST_TOKEN = "test-token-for-dashboard-api-that-is-long-enough"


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
        ("127.0.0.1", 0),
        make_dashboard_handler(registry, store, api_token=TEST_TOKEN),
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


def _get(base, path, *, token=TEST_TOKEN):
    headers = {"Authorization": f"Bearer {token}"} if token is not None else {}
    request = Request(f"{base}{path}", headers=headers)
    with urlopen(request) as response:
        return response.status, json.loads(response.read())


def test_http_api_health_is_public_and_api_routes_require_bearer_token(tmp_path):
    registry, store = _seed(tmp_path)
    with _api(registry, store) as base:
        status, health = _get(base, "/healthz", token=None)
        assert status == 200
        assert health == {"status": "ok", "api_version": "1"}

        for token in (None, "wrong-token-value-that-is-also-long-enough"):
            with pytest.raises(HTTPError) as denied:
                _get(base, "/api/v1/overview", token=token)
            assert denied.value.code == 401
            payload = json.loads(denied.value.read())
            assert payload == {
                "error": "unauthorized",
                "message": "valid bearer token required",
            }
            assert TEST_TOKEN not in json.dumps(payload)

        status, overview = _get(base, "/api/v1/overview")
        assert status == 200
        assert overview["experiment_count"] == 2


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
            _get(base, "/api/v1/compare?ids=baseline")
        assert missing.value.code == 400
        assert json.loads(missing.value.read())["error"] == "invalid_request"

        with pytest.raises(HTTPError) as unknown:
            _get(base, "/api/v1/unknown")
        assert unknown.value.code == 404

        request = Request(
            f"{base}/api/v1/overview",
            headers={"Authorization": f"Bearer {TEST_TOKEN}"},
            method="POST",
        )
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


def test_dashboard_server_refuses_non_loopback_binding(tmp_path, monkeypatch):
    monkeypatch.delenv(TOKEN_ENV, raising=False)
    monkeypatch.delenv(TOKEN_FILE_ENV, raising=False)
    with pytest.raises(ValueError, match="loopback"):
        serve_dashboard(
            tmp_path / "datasets",
            tmp_path / "experiments",
            host="0.0.0.0",
            port=8765,
        )


def test_load_api_token_accepts_environment_and_secret_file(tmp_path):
    secret_file = tmp_path / "api-token"
    secret_file.write_text(TEST_TOKEN, encoding="utf-8")
    assert load_api_token({TOKEN_ENV: TEST_TOKEN}) == TEST_TOKEN
    assert load_api_token({TOKEN_FILE_ENV: str(secret_file)}) == TEST_TOKEN


@pytest.mark.parametrize(
    "environment",
    [
        {},
        {TOKEN_ENV: "short"},
        {TOKEN_ENV: TEST_TOKEN, TOKEN_FILE_ENV: "also-configured"},
        {TOKEN_FILE_ENV: "/definitely/missing/a-eval-token"},
    ],
)
def test_load_api_token_rejects_missing_weak_or_ambiguous_configuration(environment):
    with pytest.raises(RuntimeError):
        load_api_token(environment)



def test_http_api_rate_limits_authenticated_routes_and_audits_without_secrets(tmp_path, caplog):
    import logging

    registry, store = _seed(tmp_path)
    server = ThreadingHTTPServer(
        ("127.0.0.1", 0),
        make_dashboard_handler(
            registry, store, api_token=TEST_TOKEN, rate_limit=2, rate_window_seconds=30
        ),
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    caplog.set_level(logging.INFO, logger="a_ai_evaluation.dashboard.audit")
    try:
        assert _get(base, "/api/v1/overview")[0] == 200
        assert _get(base, "/api/v1/overview")[0] == 200
        with pytest.raises(HTTPError) as limited:
            _get(base, "/api/v1/overview?private_query=must-not-be-logged")
        assert limited.value.code == 429
        assert limited.value.headers["Retry-After"] == "30"
        payload = json.loads(limited.value.read())
        assert payload["error"] == "rate_limited"
        assert TEST_TOKEN not in caplog.text
        assert "private_query" not in caplog.text
        assert "dashboard_api_request" in caplog.text
        assert "route=/api/v1/overview" in caplog.text
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_in_memory_rate_limiter_resets_and_bounds_client_state():
    now = [100.0]
    limiter = InMemoryRateLimiter(
        limit=1, window_seconds=10, max_clients=1, clock=lambda: now[0]
    )
    assert limiter.allow("client-a") == (True, 0)
    assert limiter.allow("client-a") == (False, 10)
    assert limiter.allow("client-b") == (False, 10)
    now[0] = 111.0
    assert limiter.allow("client-b") == (True, 0)



def test_http_api_persists_redacted_security_audit_events(tmp_path):
    from a_ai_evaluation.audit import read_audit_events, verify_audit_log

    registry, store = _seed(tmp_path)
    audit = tmp_path / "security-audit.jsonl"
    server = ThreadingHTTPServer(
        ("127.0.0.1", 0),
        make_dashboard_handler(
            registry, store, api_token=TEST_TOKEN, audit_file=audit,
        ),
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        assert _get(base, "/api/v1/overview?secret_query=do-not-record")[0] == 200
        with pytest.raises(HTTPError) as denied:
            _get(base, "/api/v1/overview", token="invalid-token-value-that-is-long-enough")
        assert denied.value.code == 401
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    events = read_audit_events(audit)
    assert [event["details"]["status"] for event in events] == [200, 401]
    assert all(event["event_type"] == "http.request" for event in events)
    serialized = json.dumps(events)
    assert TEST_TOKEN not in serialized
    assert "secret_query" not in serialized
    assert verify_audit_log(audit)["event_count"] == 2


def test_http_api_fails_closed_when_audit_log_is_tampered(tmp_path):
    from a_ai_evaluation.audit import append_audit_event

    registry, store = _seed(tmp_path)
    audit = tmp_path / "security-audit.jsonl"
    append_audit_event(audit, "prior.event")
    record = json.loads(audit.read_text())
    record["event_type"] = "tampered"
    audit.write_text(json.dumps(record) + "\n")
    server = ThreadingHTTPServer(
        ("127.0.0.1", 0),
        make_dashboard_handler(
            registry, store, api_token=TEST_TOKEN, audit_file=audit,
        ),
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with pytest.raises(HTTPError) as unavailable:
            _get(f"http://127.0.0.1:{server.server_port}", "/api/v1/overview")
        assert unavailable.value.code == 503
        assert json.loads(unavailable.value.read())["error"] == "audit_unavailable"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)



@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE", "OPTIONS", "TRACE"])
def test_http_api_rejects_all_non_get_methods_consistently(tmp_path, method):
    registry, store = _seed(tmp_path)
    with _api(registry, store) as base:
        request = Request(
            f"{base}/api/v1/overview",
            headers={"Authorization": f"Bearer {TEST_TOKEN}"},
            method=method,
        )
        with pytest.raises(HTTPError) as rejected:
            urlopen(request)
        assert rejected.value.code == 405
        payload = json.loads(rejected.value.read())
        assert payload == {
            "error": "method_not_allowed",
            "message": "dashboard API is read-only",
        }


def test_http_api_rejects_unauthenticated_non_get_method(tmp_path):
    registry, store = _seed(tmp_path)
    with _api(registry, store) as base:
        request = Request(f"{base}/api/v1/overview", method="PUT")
        with pytest.raises(HTTPError) as rejected:
            urlopen(request)
        assert rejected.value.code == 401
        assert json.loads(rejected.value.read())["error"] == "unauthorized"


def test_http_api_non_get_with_unrelated_scope_returns_method_not_allowed(tmp_path):
    keys = tmp_path / "keys.json"
    key = create_api_key(keys, "datasets-reader", ["datasets:read"])
    server = ThreadingHTTPServer(
        ("127.0.0.1", 0),
        make_dashboard_handler(
            tmp_path / "datasets", tmp_path / "experiments", api_keys_file=keys
        ),
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        request = Request(
            f"http://127.0.0.1:{server.server_port}/api/v1/overview",
            headers={"Authorization": f"Bearer {key['secret']}"},
            method="POST",
        )
        with pytest.raises(HTTPError) as rejected:
            urlopen(request)
        assert rejected.value.code == 405
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


@pytest.mark.parametrize("credential_kind", ["api_key", "session"])
def test_http_api_fails_closed_for_malformed_credential_store(tmp_path, credential_kind):
    keys = tmp_path / "keys.json"
    key = create_api_key(keys, "dashboard-reader", ["overview:read"])
    sessions = tmp_path / "sessions.json"
    if credential_kind == "api_key":
        keys.write_text('{"schema_version":"1.0","keys":[null]}', encoding="utf-8")
        token = key["secret"]
    else:
        session = create_session(sessions, keys, key["secret"])
        sessions.write_text('{"schema_version":"1.0","sessions":[null]}', encoding="utf-8")
        token = session["secret"]

    server = ThreadingHTTPServer(
        ("127.0.0.1", 0),
        make_dashboard_handler(
            tmp_path / "datasets", tmp_path / "experiments",
            api_keys_file=keys, sessions_file=sessions,
        ),
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        request = Request(
            f"http://127.0.0.1:{server.server_port}/api/v1/overview",
            headers={"Authorization": f"Bearer {token}"},
        )
        with pytest.raises(HTTPError) as rejected:
            urlopen(request)
        assert rejected.value.code == 401
        payload = json.loads(rejected.value.read())
        assert payload == {
            "error": "unauthorized",
            "message": "valid bearer token required",
        }
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_http_api_does_not_log_audit_exception_details(tmp_path, caplog, monkeypatch):
    import logging

    from a_ai_evaluation import http_api

    registry, store = _seed(tmp_path)
    private_path = str(tmp_path / "private-secret-location")
    def fail_audit(*args, **kwargs):
        raise OSError(f"cannot write {private_path}")

    monkeypatch.setattr(http_api, "append_audit_event", fail_audit)
    caplog.set_level(logging.ERROR, logger="a_ai_evaluation.dashboard.audit")
    server = ThreadingHTTPServer(
        ("127.0.0.1", 0),
        make_dashboard_handler(
            registry, store, api_token=TEST_TOKEN, audit_file=tmp_path / "audit.jsonl"
        ),
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with pytest.raises(HTTPError) as rejected:
            _get(f"http://127.0.0.1:{server.server_port}", "/api/v1/overview")
        assert rejected.value.code == 503
        assert json.loads(rejected.value.read())["error"] == "audit_unavailable"
        assert "dashboard_audit_write_failed" in caplog.text
        assert private_path not in caplog.text
        assert "Traceback" not in caplog.text
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_http_api_head_error_has_no_response_body(tmp_path):
    registry, store = _seed(tmp_path)
    with _api(registry, store) as base:
        request = Request(
            f"{base}/api/v1/overview",
            headers={"Authorization": f"Bearer {TEST_TOKEN}"},
            method="HEAD",
        )
        with pytest.raises(HTTPError) as rejected:
            urlopen(request)
        assert rejected.value.code == 405
        assert rejected.value.read() == b""



@pytest.mark.parametrize(
    "path,required_scope",
    [
        ("/api/v1/overview", "overview:read"),
        ("/api/v1/datasets", "datasets:read"),
        ("/api/v1/experiments", "experiments:read"),
        ("/api/v1/compare?ids=baseline,candidate", "compare:read"),
        ("/api/v1/rank?ids=baseline,candidate", "rank:read"),
        (
            "/api/v1/regression?baseline_id=baseline&candidate_id=candidate",
            "regression:read",
        ),
    ],
)
def test_http_api_enforces_each_endpoint_scope_for_allow_and_deny(
    tmp_path, path, required_scope
):
    registry, store = _seed(tmp_path)
    keys = tmp_path / "keys.json"
    allowed = create_api_key(keys, "allowed", [required_scope])
    unrelated_scope = "datasets:read" if required_scope != "datasets:read" else "overview:read"
    denied = create_api_key(keys, "denied", [unrelated_scope])
    server = ThreadingHTTPServer(
        ("127.0.0.1", 0),
        make_dashboard_handler(
            registry, store, api_keys_file=keys,
        ),
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        request = Request(
            f"{base}{path}",
            headers={"Authorization": f"Bearer {allowed['secret']}"},
        )
        with urlopen(request) as response:
            assert response.status == 200

        request = Request(
            f"{base}{path}",
            headers={"Authorization": f"Bearer {denied['secret']}"},
        )
        with pytest.raises(HTTPError) as forbidden:
            urlopen(request)
        assert forbidden.value.code == 403
        assert json.loads(forbidden.value.read()) == {
            "error": "forbidden",
            "message": "API key lacks the required scope",
        }
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)



def test_http_api_server_header_does_not_disclose_python_runtime(tmp_path):
    registry, store = _seed(tmp_path)
    with _api(registry, store) as base:
        request = Request(f"{base}/healthz")
        with urlopen(request) as response:
            assert response.headers["Server"] == "a-ai-evaluation-dashboard/1.0"
            assert "Python" not in response.headers["Server"]
