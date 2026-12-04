# Security Incident Response

The incident command turns the existing read-only security alert analysis into
operator playbooks. It is offline and does not create incident state, modify
credentials, block clients, send notifications, or write to the audit trail.

## Run

    a-eval incidents
    a-eval incidents --store .a-eval/security-audit.jsonl --window-seconds 900

The command uses the same audit path and alert thresholds as `a-eval alerts`.
A valid hash chain is verified before any alert is trusted. Output is JSON with
a stable schema, severity counts, safe evidence identifiers, and recommended
operator actions.

If the audit file is missing, unreadable, incomplete, or fails hash-chain
verification, the command emits one **critical audit-integrity incident**.
It does not include alerts read from an unverified file. Preserve the affected
file for investigation; do not repair or overwrite it in place.

## Response playbooks

| Signal | Severity | Initial response |
|---|---|---|
| Administrator role granted | Critical | Verify authorization, inspect key ownership/activity, revoke through approved process if unauthorized |
| Other API key role change | Medium | Confirm change request and review key activity |
| Repeated HTTP 401 | High | Validate client identity, correlate nearby events, assess credential exposure |
| Repeated HTTP 403 | Medium | Check intended role/scopes; investigate probing without broadening access |
| Repeated HTTP 429 | Medium | Distinguish legitimate load from retry loops or abuse |
| API key revoked | Medium | Confirm authorized revocation and integration impact |
| Session revoked | Low | Confirm expected termination and inspect parent key if unexpected |
| Audit integrity failure | Critical | Stop trusting the log, preserve forensic copy, investigate, restore only from protected backup, re-verify |

The JSON actions provide a checklist, not automatic remediation. Operators
must follow their organization's authorization and evidence-preservation
procedures. Alerts are signals rather than proof of compromise.

## Safety boundaries

- Read-only: no credentials, sessions, permissions, or network controls change.
- No incident database, deduplication, background worker, telemetry, or outbound
  notification is introduced.
- Only a fixed allowlist of alert evidence fields is copied into incident output;
  raw event details, request bodies, query strings, tokens, and secrets are not.
- A failed audit verification suppresses all alert-derived details because
  unverified evidence must not be presented as trustworthy.
