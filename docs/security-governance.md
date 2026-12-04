# Security Governance and Compliance Readiness

The `a-eval governance` command creates a read-only snapshot of selected local
security-control evidence. It supports operational reviews and compliance
readiness discussions; it is **not** a SOC 2, ISO 27001, or other formal
certification or audit opinion.

## Generate a report

```bash
a-eval governance \
  --audit-store .a-eval/security-audit.jsonl \
  --keys-store .a-eval/api-keys.json \
  --sessions-store .a-eval/sessions.json \
  --review-after-days 90
```

The report contains audit hash-chain verification, API-key inventory counts
(active/revoked), active administrator-key count, age-based key review counts,
and session inventory counts (active, expired-but-not-revoked, revoked).
Control statuses are `pass`, `review`, `fail`, or `not_configured`.

Credential secrets, token hashes, and session digests are never included.
When audit integrity fails or the audit file is unavailable, the command
fails closed and suppresses all credential inventory details.

## Interpretation and operational policy

- An active administrator key or an active key at/over the review age produces
  a review finding. This prompts authorized human review; it is not proof of misuse.
- Expired sessions are reported but are not deleted automatically.
- Missing credential-store paths are reported as `not_configured`.
- Retention and archival decisions belong in a separately approved policy.
  This tool never deletes, truncates, rotates, or rewrites audit evidence.
- Protect credential stores and audit files with OS permissions, access
  controls, and independently protected backups.
- Audit actor labels are caller-supplied attribution metadata, not proof of an
  authenticated human identity.
- Local hash chaining detects modification within the available file but does
  not itself provide remote immutability, trusted time, or backup protection.

## Scope limitations

This report does not assess deployment infrastructure, host hardening, TLS,
network controls, organizational approvals, evidence completeness, personnel
processes, or all requirements of any compliance framework. A successful
report must not be represented as certification or proof of compliance.
No credentials, roles, sessions, or retention settings are changed.
