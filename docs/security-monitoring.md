# Security Alerts and Monitoring

The monitoring layer evaluates the local, hash-verified security audit trail.
It is read-only, stateless, and offline: it does not start a background
service, send notifications, persist alert state, or transmit telemetry.

## Run a monitoring check

    a-eval alerts
    a-eval alerts --window-seconds 900 --failed-auth-threshold 6 --forbidden-threshold 4 --rate-limit-threshold 12

The command reads the same file configured by `A_EVAL_AUDIT_LOG_FILE`
(default `.a-eval/security-audit.jsonl`). It verifies the complete hash chain
before evaluating events. A corrupt or incomplete audit trail causes the
command to fail rather than produce potentially misleading results.

## Detection rules

| Rule | Default threshold | Severity |
|---|---:|---|
| Repeated authentication failures (HTTP 401) | 5 per actor / 5 min | High |
| Repeated permission denials (HTTP 403) | 5 per actor / 5 min | Medium |
| Repeated rate-limit responses (HTTP 429) | 10 per actor / 5 min | Medium |
| API key role changed to admin | Every event | Critical |
| Other API key role change | Every event | Medium |
| API key revoked | Every event | Medium |
| Session revoked | Every event | Low |

HTTP thresholds are grouped by actor so failures from different clients are
not combined. Role changes and credential revocations produce one alert per
matching event. Alert records include safe identifiers and event times, never
bearer secrets, token digests, query strings, authorization headers, or
request/response bodies.

Only events with valid timestamps inside the trailing window are considered.
Future-dated and out-of-window events are ignored. The window and all numeric
thresholds are configurable positive integers. The JSON response includes
the number of events analyzed, alert count, severity totals, and alert details.

## Operational model and limitations

The output is a point-in-time evaluation of the selected window. Running the
command again may report the same event again; no deduplication state is kept.
Use an external scheduler if periodic checks are desired. The command prints
JSON to stdout, so an operator can route the output to an existing local
monitoring workflow. Notifications, automatic key revocation, IP blocking,
and remote alert delivery are deliberately out of scope.

Alerts are rule-based signals, not proof of compromise. Shared NAT addresses,
automated clients, legitimate permission changes, and administrative rotations
can produce alerts. Tune thresholds to the deployment and correlate alerts
with authorized change records before taking action. The audit trail itself
must be protected and backed up as described in [Security Audit Trail](dashboard-audit.md).
