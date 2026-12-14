# Local Dashboard HTTP API

The optional HTTP adapter exposes the read-only dashboard queries over a small
JSON API. It uses Python's standard library only; no web framework or runtime
dependency is added.

## Configure authentication

Every /api/v1/* endpoint requires an HTTP Bearer token. The unauthenticated
/healthz liveness endpoint is the only exception.

Configure exactly one of these environment variables before starting the
server:

- A_EVAL_API_TOKEN: the token value (at least 32 characters).
- A_EVAL_API_TOKEN_FILE: path to a local text file containing the token.

Generate a high-entropy token locally, for example with
python -c "import secrets; print(secrets.token_urlsafe(48))".
For a token file on POSIX systems, restrict access to its owner
(chmod 600 /path/to/a-eval-api-token). Keep the token and token file out of
version control, logs, shell history, and shared folders. Do not pass the token
as a command-line argument. The server refuses to start if the token is absent,
too short, unreadable, or configured through both variables.

## Start the server

```bash
export A_EVAL_API_TOKEN_FILE="$HOME/.config/a-eval/api-token"
a-eval dashboard --host 127.0.0.1 --port 8765 \
  --datasets-store .a-eval/datasets \
  --experiments-store .a-eval/experiments
```

The server binds to a loopback interface only. Non-loopback bind addresses are
rejected even when a token is configured; authentication does not replace TLS
or a deliberate remote-deployment security design. Stop it with Ctrl+C.

## Authenticate requests

Send the token in the standard Authorization header:

```bash
curl -H "Authorization: Bearer $A_EVAL_API_TOKEN" \
  http://127.0.0.1:8765/api/v1/overview
```

Do not put tokens in query strings. Missing or invalid credentials receive
HTTP 401 with a generic response; token values are never returned in errors
or written to request logs. Token comparison uses a constant-time comparison.

## Rate limiting and audit events

The server applies a per-client-IP in-memory fixed-window limit to all
/api/v1/* requests, including requests with missing or invalid credentials.
The default is 60 requests per client per 60-second window. Requests over the
limit receive HTTP 429 and a Retry-After header. The limiter is thread-safe,
keeps at most 1,024 client buckets, and drops expired buckets. Its counters
reset when the process restarts; this is a lightweight local guard, not a
distributed abuse-prevention service.

Dashboard API responses are appended to a local tamper-evident JSONL
security audit trail. The default path is `.a-eval/security-audit.jsonl`;
set `A_EVAL_AUDIT_LOG_FILE` to choose another destination. HTTP events record
the method, route path (without query string), status code, and client IP.
Authentication failures and rate-limited requests are included by status.
Authorization headers, tokens, query parameters, request/response bodies, and
secrets are never stored. The file uses a SHA-256 hash chain and owner-only
permissions on POSIX systems. If the configured trail is unavailable or fails
integrity verification, API responses fail closed with HTTP 503.

Use `a-eval audit verify` and `a-eval audit list --limit 100` to inspect the
verified trail. See [Security Audit Trail](dashboard-audit.md) for its event
schema, integrity guarantees, and operational limitations.

## Endpoints

All endpoints are read-only and return JSON. Responses include
Cache-Control: no-store.

| Method | Path | Purpose |
|---|---|---|
| GET | /healthz | Unauthenticated liveness check |
| GET | /api/v1/overview | Dataset/experiment counts and latest experiment |
| GET | /api/v1/datasets | Registered dataset versions |
| GET | /api/v1/experiments | Compact saved experiment rows |
| GET | /api/v1/compare?ids=run-a,run-b | Historical comparison |
| GET | /api/v1/rank?ids=run-a,run-b | Weighted ranking |
| GET | /api/v1/rank?ids=run-a,run-b&weights=%7B%22quality%22%3A0.7%2C%22speed%22%3A0.3%7D | Ranking with explicit JSON weights |
| GET | /api/v1/regression?baseline_id=run-a&candidate_id=run-b | Regression check |

Comparison, ranking, and regression use the same validation and metric rules as
the Python dashboard service. Regression requires matching dataset fingerprints
and aligned case IDs.

## Error behavior and boundaries

- Missing or invalid bearer credentials on API routes return HTTP 401.
- Invalid or incomplete query parameters return HTTP 400.
- Unknown routes and missing records return HTTP 404.
- Non-GET methods on API routes require valid authentication and return HTTP 405; method rejection does not require an endpoint read scope. This includes standard and unsupported methods; no write endpoints exist.
- A malformed or unreadable credential store fails authentication with the same generic HTTP 401 response rather than exposing parser, filesystem, or record details.
- If audit persistence fails, the server returns HTTP 503 and logs only a generic event label; exception text and filesystem paths are not written to the application audit logger.
- Storage failures return a generic HTTP 500 response without exposing local
  filesystem paths.
- The API reads only the configured local stores. It does not invoke model
  providers, access the network on their behalf, mutate records, or persist
  dashboard state.
- There is no TLS, CORS policy, pagination, or remote deployment support.
  Keep the service on loopback; do not expose it through a reverse proxy or
  port forward.


## Multiple application keys and scopes

For independent credentials, create a local key store and configure
`A_EVAL_API_KEYS_FILE` instead of the legacy token variables. The key store
contains SHA-256 digests only; a newly generated high-entropy secret is shown
once by the CLI and cannot be recovered later. The store is written with
owner-only permissions (0600 on POSIX systems).

```bash
a-eval dashboard-keys --store "$HOME/.config/a-eval/api-keys.json" create \
  --name reporting-service --scopes overview:read datasets:read
a-eval dashboard-keys --store "$HOME/.config/a-eval/api-keys.json" list
a-eval dashboard-keys --store "$HOME/.config/a-eval/api-keys.json" revoke KEY_ID
export A_EVAL_API_KEYS_FILE="$HOME/.config/a-eval/api-keys.json"
a-eval dashboard
```

Supported scopes are `overview:read`, `datasets:read`,
`experiments:read`, `compare:read`, `rank:read`, and
`regression:read`. A request without the endpoint's scope receives HTTP 403;
invalid or revoked keys receive HTTP 401. Revocation takes effect on the next
request. The key-store mode and legacy token configuration are mutually
exclusive. Keep the file private and backed up securely; losing it requires
issuing replacement keys. Key management is local CLI functionality only;
there are no HTTP key-creation or revocation endpoints.


## Expiring dashboard sessions

When using the multi-key authentication mode, clients may exchange an API key
for a shorter-lived session through the local CLI. The API key is entered with
hidden terminal input and is not placed in shell history:

```bash
a-eval dashboard-sessions --keys-store "$HOME/.config/a-eval/api-keys.json" \
  --store "$HOME/.config/a-eval/sessions.json" create --ttl 28800
a-eval dashboard-sessions --store "$HOME/.config/a-eval/sessions.json" list
a-eval dashboard-sessions --store "$HOME/.config/a-eval/sessions.json" revoke SESSION_ID
```

The default session lifetime is 8 hours; configurable lifetimes range from
60 seconds to 30 days. The generated `aesess_` bearer secret is displayed once,
while the store persists only its SHA-256 digest. Sessions inherit the
originating API key's scopes and are rejected after expiry, individual
revocation, or revocation of their parent API key. Session metadata never
includes the secret. The store is written atomically with owner-only
permissions (0600 on POSIX systems).

Set `A_EVAL_SESSIONS_FILE` to choose the session store path; the default is
`.a-eval/sessions.json`. Session creation and revocation are local CLI
operations, not HTTP endpoints. Legacy single-token mode remains unchanged;
session issuance requires the multi-key API key store.


## Security audit trail

The dashboard server persists verified, hash-chained request events by default
to .a-eval/security-audit.jsonl. Set A_EVAL_AUDIT_LOG_FILE to choose a protected
location. The log records method, route without query parameters, status, and
client IP; it never records bearer tokens, query strings, or request/response
bodies. If the configured audit trail is corrupt or cannot be written, API
requests fail closed with HTTP 503.

The same file records local API-key and session creation, revocation, and
role changes performed by the CLI. Verify and inspect it with:

    a-eval audit verify
    a-eval audit list --limit 100

See [Dashboard Security Audit Trail](dashboard-audit.md) for integrity
properties, retention guidance, and operational limits.
