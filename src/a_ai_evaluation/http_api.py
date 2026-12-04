"""Read-only local HTTP API for dashboard queries."""

from __future__ import annotations

import ipaddress
import json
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


class DashboardRequestHandler(BaseHTTPRequestHandler):
    """HTTP handler; configure storage paths through a bound subclass."""

    registry_dir: str | Path = ".a-eval/datasets"
    experiment_store: str | Path = ".a-eval/experiments"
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

    @staticmethod
    def _one(query: dict[str, list[str]], key: str, *, required: bool = True) -> str | None:
        values = query.get(key, [])
        if len(values) > 1 or (required and (len(values) != 1 or not values[0])):
            raise ValueError(f"query parameter '{key}' must be supplied exactly once")
        return values[0] if values else None

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlsplit(self.path)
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
                {\n                    "error": "not_found",\n                    "message": "requested record or local store was not found",\n                },
            )
        except (OSError, KeyError):
            self._send_json(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                {\n                    "error": "storage_error",\n                    "message": "local dashboard data could not be read",\n                },
            )

    def do_POST(self) -> None:  # noqa: N802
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
) -> type[DashboardRequestHandler]:
    """Create a handler bound to explicit local storage directories."""
    return type(
        "ConfiguredDashboardRequestHandler",
        (DashboardRequestHandler,),
        {
            "registry_dir": Path(registry_dir),
            "experiment_store": Path(experiment_store),
        },
    )


def serve_dashboard(
    registry_dir: str | Path = ".a-eval/datasets",
    experiment_store: str | Path = ".a-eval/experiments",
    *,
    host: str = "127.0.0.1",
    port: int = 8765,
) -> None:
    """Serve the read-only dashboard API; loopback binding is the safe default."""
    if not isinstance(port, int) or isinstance(port, bool) or not 0 <= port <= 65535:
        raise ValueError("port must be an integer between 0 and 65535")
    if host != "localhost":
        try:
            loopback = ipaddress.ip_address(host).is_loopback
        except ValueError as exc:
            raise ValueError("dashboard API must bind to a loopback address") from exc
        if not loopback:
            raise ValueError("dashboard API must bind to a loopback address")
    server = ThreadingHTTPServer(
        (host, port), make_dashboard_handler(registry_dir, experiment_store)
    )
    try:
        print(f"Dashboard API listening on http://{host}:{server.server_port}")
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
