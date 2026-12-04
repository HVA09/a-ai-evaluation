# Security Alerts and Monitoring

The monitoring CLI evaluates the existing local, hash-verified audit trail.
It is read-only and offline: it does not start a background service, send
notifications, persist alert state, or transmit telemetry.

## Run a monitoring check

    a-eval alerts
    a-eval alerts --window-seconds 900 --failed-auth-threshold 6 --forbidden-threshold 4 --rate-limit-threshold 12

The command reads the same file configured by `A_EVAL_AUDIT_LOG_FILE`
(default `.a-eval/security-audit.jsonl`). It verifies the complete hash chain
before evaluating events. A corrupt or incomplete audit trail causes the
command to fail rather than produce potentially misleading results.

## Detection rules

| Rule | Default | Severity |
|---|---:|---|
| Repeated authentication failures (HTTP 401) | 5 per actor / 5 min | High |
| Repeated authorization denials (HTTP 403) | 5 per actor / 5 min | Medium |
| Repeated rate-limit responses (HTTP 429) | 10 per actor / 5 min | Medium |
| API key role changed to admin | Every event | Critical |
| Other API key role change | Every event | Medium |
| API key revoked | Every event | Medium |
| Session revoked | Every event | Low |

Events are grouped by actor so unrelated clients do not combine toward a
threshold. Only timestamped events inside the trailing window are considered;
future and out-of-window events are ignored. The output contains safe metadata
and event times, never request payloads, query strings, authorization headers,
or credentials.

## Operational model and limitations

The output is a point-in-time evaluation of the selected window. Running the
command again may report the same event again; no deduplication state is kept.
Use an external scheduler if periodic checks are desired. The command prints
JSON to stdout so an operator can route results to an existing local workflow.
Notifications, automatic key revocation, IP blocking, and remote alert delivery
are deliberately out of scope.

Alerts are rule-based signals, not proof of compromise. Shared NAT addresses,
automated clients, legitimate permission changes, and administrative rotations
can produce alerts. Tune thresholds to the deployment and correlate alerts
with authorized change records before taking action. Protect and back up the
underlying audit trail as described in [Security Audit Trail](dashboard-audit.md).
