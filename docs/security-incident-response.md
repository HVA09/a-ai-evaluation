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

**Backup recovery trust requirement:** restore requires a SHA-256 digest
obtained independently of the candidate backup and verifies the exact bytes
before parsing or replacing the live store. A missing or incorrect digest
fails closed. Operators must retrieve the expected digest from a separately
protected manifest or trusted inventory; calculating it from the candidate
backup at restore time does not authenticate that backup. The control does not
protect against an attacker who can alter both backup and trust source. Follow
the [Credential Backup Recovery](credential-backup-recovery.md) workflow and
retain the separate tracking record in
[Security follow-up #2](https://github.com/HVA09/a-ai-evaluation/issues/2).

## Safety boundaries

- Read-only: no credentials, sessions, permissions, or network controls change.
- No incident database, deduplication, background worker, telemetry, or outbound
  notification is introduced.
- Only a fixed allowlist of alert evidence fields is copied into incident output;
  raw event details, request bodies, query strings, tokens, and secrets are not.
- A failed audit verification suppresses all alert-derived details because
  unverified evidence must not be presented as trustworthy.


## Incident case lifecycle

Alerts remain ephemeral signals. When an operator decides a signal needs
tracked response, create a case in the same verified audit trail:

    a-eval incident-cases open INC-2026-001 --severity high \
      --alert-code repeated_authentication_failures --actor analyst --owner security-team
    a-eval incident-cases list
    a-eval incident-cases transition INC-2026-001 --status triaged \
      --actor responder --expected-revision 1
    a-eval incident-cases transition INC-2026-001 --status contained \
      --actor responder --expected-revision 2
    a-eval incident-cases transition INC-2026-001 --status resolved \
      --actor reviewer --expected-revision 3
    a-eval incident-cases transition INC-2026-001 --status closed \
      --actor reviewer --expected-revision 4

Allowed transitions are **open → triaged → contained → resolved → closed**.
A resolved case may return to triaged if follow-up work reopens it. Closed
cases are terminal. Every opening and transition is appended to the existing
tamper-evident audit chain; current state is reconstructed from verified events,
not stored in a separately mutable case database. A revision number is required
for every transition to reject stale updates.

Lifecycle events contain only the case ID, severity, alert code, status, owner,
and operator-supplied actor label. Do not put secrets, tokens, request content,
or personal data in these fields. The actor label is an audit attribution field,
not an authentication mechanism: local CLI access must be controlled by the
host operating system and organizational procedures.

If the audit chain is invalid, listing or changing cases fails closed. There
is no delete operation, no automatic containment, no automatic credential
revocation, and no claim that a case status proves remediation succeeded.
