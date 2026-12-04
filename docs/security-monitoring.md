# Security Alerts and Monitoring

The monitoring layer evaluates the local, hash-verified security audit trail.
It is read-only, stateless, and offline: it does not start a background
service, send notifications, persist alert state, or transmit telemetry.

## Run a monitoring check

    a-eval alerts
    a-eval alerts --window-seconds 900 --failed-auth-threshold 6 --forbidden-threshold 4

The command reads the same file configured by `A_EVAL_AUDIT_LOG_FILE`
(default `.a-eval/security-audit.jsonl`). It verifies the complete hash chain
before evaluating events. A corrupt or incomplete audit trail causes the
command to fail rather than produce potentially misleading results.

## Detection rules

| Rule | Default | Severity | Behavior |
|---|---:|---|---|
| Repeated authentication failures (HTTP 401) | 5 per actor / 10 min | High | Groups by client actor; does not combine different clients |
| Repeated permission denials (HTTP 403) | 5 per actor / 10 min | Medium | Groups by client actor |
| API key role changed to admin | Every event | High | Includes key ID and old/new role, never the secret |
| Other API key role change | Every event | Medium | Records the role transition |
| API key revoked | Every event | Info | Reports safe key ID metadata |
| Session revoked | Every event | Info | Reports safe session and parent key IDs |

Only events with valid timestamps inside the trailing window are considered.
Future-dated and out-of-window events are ignored. Thresholds are configurable
positive values. The output contains counts and event times, not request
payloads, query strings, authorization headers, or credentials.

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
