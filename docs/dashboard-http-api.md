# Local Dashboard HTTP API

The optional HTTP adapter exposes the read-only dashboard queries over a small
JSON API. It uses Python's standard library only; no web framework or runtime
dependency is added.

## Start the server

```bash
a-eval dashboard --host 127.0.0.1 --port 8765 \
  --datasets-store .a-eval/datasets \
  --experiments-store .a-eval/experiments
```

The server binds to a loopback interface only. Non-loopback bind addresses are
rejected because this initial API has no authentication or TLS. Do not expose
the service through a reverse proxy or port forward. Stop it with Ctrl+C.

## Endpoints

All endpoints are read-only and return JSON. Responses include
`Cache-Control: no-store`.

| Method | Path | Purpose |
|---|---|---|
| GET | `/healthz` | Liveness check |
| GET | `/api/v1/overview` | Dataset/experiment counts and latest experiment |
| GET | `/api/v1/datasets` | Registered dataset versions |
| GET | `/api/v1/experiments` | Compact saved experiment rows |
| GET | `/api/v1/compare?ids=run-a,run-b` | Historical comparison |
| GET | `/api/v1/rank?ids=run-a,run-b` | Weighted ranking |
| GET | `/api/v1/rank?ids=run-a,run-b&weights=%7B%22quality%22%3A0.7%2C%22speed%22%3A0.3%7D` | Ranking with explicit JSON weights |
| GET | `/api/v1/regression?baseline_id=run-a&candidate_id=run-b` | Regression check |

Comparison, ranking, and regression use the same validation and metric rules as
the Python dashboard service. Regression requires matching dataset fingerprints
and aligned case IDs.

## Error behavior and boundaries

- Invalid or incomplete query parameters return HTTP 400.
- Unknown routes and missing records return HTTP 404.
- Non-GET methods return HTTP 405; no write endpoints exist.
- Storage failures return a generic HTTP 500 response without exposing local
  filesystem paths.
- The API reads only the configured local stores. It does not invoke model
  providers, access the network on their behalf, mutate records, or persist
  dashboard state.
- There is no authentication, authorization, CORS policy, TLS, pagination, or
  remote deployment support in this initial local-only version.
