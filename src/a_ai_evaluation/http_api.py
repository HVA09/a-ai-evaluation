"""Read-only local HTTP API for dashboard queries with bearer authentication."""

from __future__ import annotations

import hmac
import ipaddress
import json
import os
from collections.abc import Mapping
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from .dashboard import (
    dashboard_compare,
    dashboard_datasets,
    dashboard_experiments,
    dashboard_overview,
    dashboard_rank,
    dashboard_regression,
)

TOKEN_ENV = "A_EVAL_API_TOKEN"
TOKEN_FILE_ENV = "A_EVAL_API_TOKEN_FILE"
MIN_TOKEN_LENGTH = 32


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
    api_token: str
    server_version = "a-ai-evaluation-dashboard/1.0"

    def _send_json(self, status: HTTPStatus, payload: Any) -> None:
        body = json.dumps(
            payload, ensure_ascii=False, allow_nan=False, separators=(",", ":")
        ).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _authorized(self) -> bool:
        header = self.headers.get("Authorization", "")
        scheme, separator, supplied = header.partition(" ")
        return (
            bool(separator)
            and scheme.lower() == "bearer"
            and bool(supplied)
            and hmac.compare_digest(supplied, self.api_token)
        )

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
        if (
            parsed.path != "/healthz"
            and parsed.path.startswith("/api/v1/")
            and not self._require_authorization()
        ):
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

    def do_POST(self) -> None:
        parsed = urlsplit(self.path)
        if parsed.path.startswith("/api/v1/") and not self._require_authorization():
            return
        self._send_json(
            HTTPStatus.METHOD_NOT_ALLOWED,
            {"error": "method_not_allowed", "message": "dashboard API is read-only"},
        )

    def log_message(self, format: str, *args: object) -> None:
        """Keep request logs concise and avoid default stderr noise."""
        return


def make_dashboard_handler(
    registry_dir: str | Path = ".a-eval/datasets",
    experiment_store: str | Path = ".a-eval/experiments",
    *,
    api_token: str,
) -> type[DashboardRequestHandler]:
    """Create a handler bound to explicit local storage directories and a token."""
    if not isinstance(api_token, str) or len(api_token) < MIN_TOKEN_LENGTH:
        raise ValueError(f"api_token must contain at least {MIN_TOKEN_LENGTH} characters")
    return type(
        "ConfiguredDashboardRequestHandler",
        (DashboardRequestHandler,),
        {
            "registry_dir": Path(registry_dir),
            "experiment_store": Path(experiment_store),
            "api_token": api_token,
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
    api_token = load_api_token()
    server = ThreadingHTTPServer(
        (host, port),
        make_dashboard_handler(registry_dir, experiment_store, api_token=api_token),
    )
    try:
        print(f"Dashboard API listening on http://{host}:{server.server_port}")
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
