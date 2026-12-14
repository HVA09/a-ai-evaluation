"""Read-only local HTTP API for dashboard queries with bearer authentication."""

from __future__ import annotations

import hmac
import ipaddress
import json
import logging
import math
import os
import threading
import time
from collections.abc import Mapping
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from .api_keys import authenticate_api_key, list_api_keys
from .audit import append_audit_event
from .dashboard import (
    dashboard_compare,
    dashboard_datasets,
    dashboard_experiments,
    dashboard_overview,
    dashboard_rank,
    dashboard_regression,
)
from .sessions import authenticate_session

TOKEN_ENV = "A_EVAL_API_TOKEN"
TOKEN_FILE_ENV = "A_EVAL_API_TOKEN_FILE"
API_KEYS_FILE_ENV = "A_EVAL_API_KEYS_FILE"
SESSIONS_FILE_ENV = "A_EVAL_SESSIONS_FILE"
AUDIT_FILE_ENV = "A_EVAL_AUDIT_LOG_FILE"
MIN_TOKEN_LENGTH = 32


DEFAULT_RATE_LIMIT = 60
DEFAULT_RATE_WINDOW_SECONDS = 60.0
MAX_RATE_LIMIT_CLIENTS = 1024
_AUDIT_LOGGER = logging.getLogger("a_ai_evaluation.dashboard.audit")


class InMemoryRateLimiter:
    """Thread-safe fixed-window limiter with bounded client state."""

    def __init__(self, limit=DEFAULT_RATE_LIMIT, window_seconds=DEFAULT_RATE_WINDOW_SECONDS, *, max_clients=MAX_RATE_LIMIT_CLIENTS, clock=time.monotonic):
        if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
            raise ValueError("rate limit must be a positive integer")
        if not isinstance(window_seconds, (int, float)) or isinstance(window_seconds, bool) or window_seconds <= 0:
            raise ValueError("rate window must be positive")
        if not isinstance(max_clients, int) or isinstance(max_clients, bool) or max_clients < 1:
            raise ValueError("max_clients must be a positive integer")
        self.limit = limit
        self.window_seconds = float(window_seconds)
        self.max_clients = max_clients
        self._clock = clock
        self._buckets = {}
        self._lock = threading.Lock()

    def allow(self, client):
        """Return whether a request is allowed and seconds until reset."""
        now = self._clock()
        with self._lock:
            bucket = self._buckets.get(client)
            if bucket is None or now - bucket[0] >= self.window_seconds:
                expired = [key for key, (started, _) in self._buckets.items() if now - started >= self.window_seconds]
                for key in expired:
                    del self._buckets[key]
                if client not in self._buckets and len(self._buckets) >= self.max_clients:
                    return False, max(1, int(self.window_seconds))
                self._buckets[client] = (now, 1)
                return True, 0
            started, count = bucket
            if count >= self.limit:
                return False, max(1, math.ceil(self.window_seconds - (now - started)))
            self._buckets[client] = (started, count + 1)
            return True, 0




def load_api_token(environ: Mapping[str, str] | None = None) -> str:
    """Load a strong bearer token from the environment or a local secret file."""
    values = os.environ if environ is None else environ
    raw_token = values.get(TOKEN_ENV)
    token_file = values.get(TOKEN_FILE_ENV)
    if raw_token and token_file:
        raise RuntimeError(f"configure only one of {TOKEN_ENV} or {TOKEN_FILE_ENV}")
    if token_file:
        try:
            raw_token = Path(token_file).expanduser().read_text(encoding="utf-8")
        except OSError:
            raise RuntimeError(
                f"cannot read the API token file configured by {TOKEN_FILE_ENV}"
            ) from None
    if raw_token is None or not raw_token.strip():
        raise RuntimeError(f"dashboard API requires {TOKEN_ENV} or {TOKEN_FILE_ENV}")
    token = raw_token.strip()
    if len(token) < MIN_TOKEN_LENGTH:
        raise RuntimeError(
            f"dashboard API token must contain at least {MIN_TOKEN_LENGTH} characters"
        )
    return token


class DashboardRequestHandler(BaseHTTPRequestHandler):
    """HTTP handler; configure storage paths and token through a bound subclass."""

    registry_dir: str | Path = ".a-eval/datasets"
    experiment_store: str | Path = ".a-eval/experiments"
    api_token: str | None
    api_keys_file: str | Path | None
    sessions_file: str | Path | None
    audit_file: str | Path | None
    api_scopes: frozenset[str]
    rate_limiter: InMemoryRateLimiter
    server_version = "a-ai-evaluation-dashboard/1.0"

    def version_string(self) -> str:
        """Avoid disclosing the Python runtime version in HTTP response headers."""
        return self.server_version

    def _send_json(self, status: HTTPStatus, payload: Any) -> None:
        route = urlsplit(self.path).path
        if route.startswith("/api/v1/") and self.audit_file is not None:
            client = self.client_address[0] if self.client_address else "unknown"
            try:
                append_audit_event(
                    self.audit_file, "http.request", actor=f"client:{client}",
                    details={"method": self.command, "route": route, "status": int(status)},
                )
            except (OSError, RuntimeError, TypeError, ValueError):
                _AUDIT_LOGGER.error("dashboard_audit_write_failed")
                status = HTTPStatus.SERVICE_UNAVAILABLE
                payload = {"error": "audit_unavailable", "message": "security audit trail is unavailable"}
        body = json.dumps(
            payload, ensure_ascii=False, allow_nan=False, separators=(",", ":")
        ).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if status == HTTPStatus.TOO_MANY_REQUESTS:
            self.send_header("Retry-After", str(self.retry_after))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)
        if route.startswith("/api/v1/"):
            client = self.client_address[0] if self.client_address else "unknown"
            _AUDIT_LOGGER.info(
                "dashboard_api_request method=%s route=%s status=%d client=%s",
                self.command, route, int(status), client,
            )

    def _authorized(self) -> bool:
        header = self.headers.get("Authorization", "")
        scheme, separator, supplied = header.partition(" ")
        if not separator or scheme.lower() != "bearer" or not supplied:
            return False
        if self.api_keys_file is not None:
            try:
                if supplied.startswith("aesess_") and self.sessions_file is not None:
                    scopes = authenticate_session(self.sessions_file, self.api_keys_file, supplied)
                else:
                    scopes = authenticate_api_key(self.api_keys_file, supplied)
            except (OSError, RuntimeError, TypeError, ValueError, KeyError):
                # A credential store may become malformed after server startup.
                # Authentication must fail closed without leaking parser or path
                # details through an uncaught request-handler exception.
                return False
            if scopes is None:
                return False
            self.api_scopes = frozenset(scopes)
            return True
        valid = self.api_token is not None and hmac.compare_digest(supplied, self.api_token)
        self.api_scopes = frozenset({"overview:read", "datasets:read", "experiments:read", "compare:read", "rank:read", "regression:read"}) if valid else frozenset()
        return valid

    def _require_authorization(self) -> bool:
        if self._authorized():
            return True
        self._send_json(
            HTTPStatus.UNAUTHORIZED,
            {"error": "unauthorized", "message": "valid bearer token required"},
        )
        return False

    @staticmethod
    def _one(query: dict[str, list[str]], key: str, *, required: bool = True) -> str | None:
        values = query.get(key, [])
        if len(values) > 1 or (required and (len(values) != 1 or not values[0])):
            raise ValueError(f"query parameter '{key}' must be supplied exactly once")
        return values[0] if values else None

    def do_GET(self) -> None:
        parsed = urlsplit(self.path)
        if parsed.path.startswith("/api/v1/"):
            client = self.client_address[0] if self.client_address else "unknown"
            allowed, retry_after = self.rate_limiter.allow(client)
            if not allowed:
                self.retry_after = retry_after
                self._send_json(HTTPStatus.TOO_MANY_REQUESTS, {
                    "error": "rate_limited", "message": "request rate limit exceeded"
                })
                return
            if not self._require_authorization():
                return
            required_scope = {
                "/api/v1/overview": "overview:read",
                "/api/v1/datasets": "datasets:read",
                "/api/v1/experiments": "experiments:read",
                "/api/v1/compare": "compare:read",
                "/api/v1/rank": "rank:read",
                "/api/v1/regression": "regression:read",
            }.get(parsed.path)
            if required_scope is not None and required_scope not in self.api_scopes:
                self._send_json(HTTPStatus.FORBIDDEN, {
                    "error": "forbidden", "message": "API key lacks the required scope"
                })
                return
        query = parse_qs(parsed.query, keep_blank_values=True)
        try:
            if parsed.path == "/healthz":
                self._send_json(HTTPStatus.OK, {"status": "ok", "api_version": "1"})
                return
            if parsed.path == "/api/v1/overview":
                payload = dashboard_overview(self.registry_dir, self.experiment_store)
            elif parsed.path == "/api/v1/datasets":
                payload = {"datasets": dashboard_datasets(self.registry_dir)}
            elif parsed.path == "/api/v1/experiments":
                payload = {"experiments": dashboard_experiments(self.experiment_store)}
            elif parsed.path == "/api/v1/compare":
                ids = self._one(query, "ids")
                payload = dashboard_compare(ids.split(","), self.experiment_store)
            elif parsed.path == "/api/v1/rank":
                ids = self._one(query, "ids")
                raw_weights = self._one(query, "weights", required=False)
                weights = None
                if raw_weights is not None:
                    weights = json.loads(raw_weights)
                    if not isinstance(weights, dict):
                        raise ValueError("weights must be a JSON object")
                payload = dashboard_rank(
                    ids.split(","), self.experiment_store, weights=weights
                )
            elif parsed.path == "/api/v1/regression":
                baseline_id = self._one(query, "baseline_id")
                candidate_id = self._one(query, "candidate_id")
                payload = dashboard_regression(
                    baseline_id, candidate_id, self.experiment_store
                )
            else:
                self._send_json(
                    HTTPStatus.NOT_FOUND,
                    {"error": "not_found", "message": "unknown API endpoint"},
                )
                return
            self._send_json(HTTPStatus.OK, payload)
        except (TypeError, ValueError) as exc:
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"error": "invalid_request", "message": str(exc)},
            )
        except FileNotFoundError:
            self._send_json(
                HTTPStatus.NOT_FOUND,
                {
                    "error": "not_found",
                    "message": "requested record or local store was not found",
                },
            )
        except (OSError, KeyError):
            self._send_json(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                {
                    "error": "storage_error",
                    "message": "local dashboard data could not be read",
                },
            )

    def _method_not_allowed(self) -> None:
        parsed = urlsplit(self.path)
        if parsed.path.startswith("/api/v1/"):
            client = self.client_address[0] if self.client_address else "unknown"
            allowed, retry_after = self.rate_limiter.allow(client)
            if not allowed:
                self.retry_after = retry_after
                self._send_json(HTTPStatus.TOO_MANY_REQUESTS, {
                    "error": "rate_limited", "message": "request rate limit exceeded"
                })
                return
            if not self._require_authorization():
                return
        self._send_json(
            HTTPStatus.METHOD_NOT_ALLOWED,
            {"error": "method_not_allowed", "message": "dashboard API is read-only"},
        )

    def do_POST(self) -> None:
        self._method_not_allowed()

    def do_PUT(self) -> None:
        self._method_not_allowed()

    def do_PATCH(self) -> None:
        self._method_not_allowed()

    def do_DELETE(self) -> None:
        self._method_not_allowed()

    def do_OPTIONS(self) -> None:
        self._method_not_allowed()

    def do_HEAD(self) -> None:
        self._method_not_allowed()

    def send_error(self, code, message=None, explain=None) -> None:
        # BaseHTTPRequestHandler otherwise emits an unauthenticated HTML 501
        # for arbitrary unsupported methods such as TRACE or custom verbs.
        if code == HTTPStatus.NOT_IMPLEMENTED and urlsplit(getattr(self, "path", "")).path.startswith("/api/v1/"):
            self._method_not_allowed()
            return
        super().send_error(code, message, explain)

    def log_message(self, format: str, *args: object) -> None:
        """Keep request logs concise and avoid default stderr noise."""
        return


def make_dashboard_handler(
    registry_dir: str | Path = ".a-eval/datasets",
    experiment_store: str | Path = ".a-eval/experiments",
    *,
    api_token: str | None = None,
    api_keys_file: str | Path | None = None,
    sessions_file: str | Path | None = None,
    audit_file: str | Path | None = None,
    rate_limit: int = DEFAULT_RATE_LIMIT,
    rate_window_seconds: float = DEFAULT_RATE_WINDOW_SECONDS,
) -> type[DashboardRequestHandler]:
    """Create a handler bound to explicit local storage directories and a token."""
    if (api_token is None) == (api_keys_file is None):
        raise ValueError("configure exactly one of api_token or api_keys_file")
    if api_token is not None and (not isinstance(api_token, str) or len(api_token) < MIN_TOKEN_LENGTH):
        raise ValueError(f"api_token must contain at least {MIN_TOKEN_LENGTH} characters")
    return type(
        "ConfiguredDashboardRequestHandler",
        (DashboardRequestHandler,),
        {
            "registry_dir": Path(registry_dir),
            "experiment_store": Path(experiment_store),
            "api_token": api_token,
            "api_keys_file": Path(api_keys_file).expanduser() if api_keys_file is not None else None,
            "sessions_file": Path(sessions_file).expanduser() if sessions_file is not None else None,
            "audit_file": Path(audit_file).expanduser() if audit_file is not None else None,
            "api_scopes": frozenset(),
            "rate_limiter": InMemoryRateLimiter(
                limit=rate_limit, window_seconds=rate_window_seconds
            ),
        },
    )


def serve_dashboard(
    registry_dir: str | Path = ".a-eval/datasets",
    experiment_store: str | Path = ".a-eval/experiments",
    *,
    host: str = "127.0.0.1",
    port: int = 8765,
) -> None:
    """Serve the authenticated read-only API on a loopback interface only."""
    if not isinstance(port, int) or isinstance(port, bool) or not 0 <= port <= 65535:
        raise ValueError("port must be an integer between 0 and 65535")
    if host != "localhost":
        try:
            loopback = ipaddress.ip_address(host).is_loopback
        except ValueError as exc:
            raise ValueError("dashboard API must bind to a loopback address") from exc
        if not loopback:
            raise ValueError("dashboard API must bind to a loopback address")
    keys_file = os.environ.get(API_KEYS_FILE_ENV)
    if keys_file:
        if os.environ.get(TOKEN_ENV) or os.environ.get(TOKEN_FILE_ENV):
            raise RuntimeError(f"configure only {API_KEYS_FILE_ENV} or the legacy token variables")
        if not Path(keys_file).expanduser().is_file():
            raise RuntimeError(f"API key store configured by {API_KEYS_FILE_ENV} does not exist")
        key_records = list_api_keys(keys_file)
        if not any(not record["revoked"] for record in key_records):
            raise RuntimeError("dashboard API key store has no active keys")
        sessions_file = os.environ.get(SESSIONS_FILE_ENV, ".a-eval/sessions.json")
        sessions_path = Path(sessions_file).expanduser()
        if sessions_path.exists():
            from .sessions import list_sessions
            list_sessions(sessions_path)
        audit_file = os.environ.get(AUDIT_FILE_ENV, ".a-eval/security-audit.jsonl")
        handler = make_dashboard_handler(
            registry_dir, experiment_store, api_keys_file=keys_file,
            sessions_file=sessions_path, audit_file=audit_file,
        )
    else:
        api_token = load_api_token()
        audit_file = os.environ.get(AUDIT_FILE_ENV, ".a-eval/security-audit.jsonl")
        handler = make_dashboard_handler(
            registry_dir, experiment_store, api_token=api_token, audit_file=audit_file
        )
    server = ThreadingHTTPServer((host, port), handler)
    try:
        print(f"Dashboard API listening on http://{host}:{server.server_port}")
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
