# Security Audit Trail

The dashboard can persist security events to a local JSON Lines file. The
default path is `.a-eval/security-audit.jsonl`; set
`A_EVAL_AUDIT_LOG_FILE` to choose another path. The file is created with
owner-only permissions (0600 on POSIX systems).

## Recorded events

The audit trail records:
- Dashboard HTTP requests, including authentication failures (401), scope
  denials (403), rate limiting (429), successful responses, and audit failures.
- API key creation, revocation, and role changes.
- Session creation and revocation.

HTTP events contain only the method, route path without query parameters,
response status, and client IP. Local credential events contain safe IDs,
role/scope metadata, and expiry metadata as applicable. Bearer secrets,
session secrets, token digests, Authorization headers, query strings, request
bodies, and response bodies are never written to the audit trail.

The server fails closed for API responses if it cannot append a required
audit event. Local key/session mutations also roll back their local store
change if audit persistence fails.

## Verify and inspect

Use the CLI to verify the complete chain before reading events:

    a-eval audit verify
    a-eval audit list --limit 100

The default path follows `A_EVAL_AUDIT_LOG_FILE`. Override it explicitly
when needed:

    a-eval audit --store /secure/path/security-audit.jsonl verify
    a-eval audit --store /secure/path/security-audit.jsonl list --limit 25

The list command returns events only after successful integrity verification.
It displays the newest requested number of events while retaining their
original sequence numbers.

## Integrity model and limitations

Each record contains a monotonically increasing sequence, UTC timestamp,
event type, actor, details, previous-record hash, and SHA-256 event hash.
Canonical JSON encoding makes verification deterministic. Verification
rejects changed records, duplicate JSON keys, non-standard JSON constants,
incomplete trailing records, reordered records, and interior deletions.
Appending to a corrupt log is refused.

This is a **tamper-evident local hash chain**, not a digital signature or a
remote immutable archive. An attacker able to replace the entire file can
rebuild the chain; truncating a valid suffix cannot be detected without an
externally anchored final hash. Back up the log to a separately controlled
location and retain verified final hashes outside the machine when stronger
assurance is required. Concurrent writes are coordinated between threads in
one process; do not share one audit file between multiple server processes.

The audit log is operationally sensitive metadata. Restrict filesystem access,
include it in protected backups, and define a retention policy appropriate to
the deployment. The project does not transmit audit events or add telemetry.
