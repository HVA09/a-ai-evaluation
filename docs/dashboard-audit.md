# Security Audit Trail

The dashboard security audit is an append-only local JSON Lines file with a
SHA-256 hash chain. It records security-relevant lifecycle events and dashboard
API requests without storing bearer credentials, request bodies, query strings,
or response bodies.

## Configure the audit destination

The default path is .a-eval/security-audit.jsonl. Override it for both the
dashboard server and CLI with:

    export A_EVAL_AUDIT_LOG_FILE="$HOME/.local/state/a-eval/security-audit.jsonl"

The file is created with owner-only permissions (0600 on POSIX). Store it
outside source control, restrict its parent directory, and include it in a
protected backup policy. The audit file can contain client IP addresses,
key/session identifiers, role changes, route names, timestamps, and response
statuses; treat it as operationally sensitive metadata.

## Events recorded

- api_key.created: key ID, label, role, and granted scopes (never the secret)
- api_key.revoked: key ID and role
- api_key.role_changed: key ID and old/new role
- session.created: session ID, parent key ID, and expiry
- session.revoked: session ID and parent key ID
- http.request: HTTP method, path without query parameters, status, and client IP

Authentication failures and rate-limited requests are represented by their
HTTP status in the request event. Authorization headers, bearer tokens,
query parameters, request/response bodies, and secret digests are excluded.

## Verify and inspect

    a-eval audit verify
    a-eval audit list --limit 100

The verifier checks sequence numbers, previous hashes, event hashes, strict
JSON structure, and complete newline-terminated records. It rejects modified,
reordered, removed interior, duplicated-key, and incomplete records. It also
refuses a symbolic-link audit target, including at the final file-open step
where the platform supports no-follow file flags. The CLI never displays
unverified events.

## Integrity and operational limits

Each event hashes its canonical JSON content and the previous event hash.
This detects edits, reordering, and interior deletion when the log is verified.
It is tamper-evident, not cryptographically immutable: an attacker who can
rewrite the entire file can recompute the chain. It is not digitally signed
and does not replace a remote append-only collector, protected backups, or
filesystem access controls.

The implementation serializes audit verification, reads, and appends
with both a process-local re-entrant lock and a sibling operating-system
advisory lock. Concurrent thread and independent-process appends are tested
for sequence and chain integrity. This protocol coordinates cooperating
processes on a supported local filesystem; it is not a multi-host or
distributed locking service. Do not share one audit file across hosts, NFS,
or cloud-synchronized folders. Export verified events to a separately
controlled retention system for production or multi-host deployments.

When the HTTP server is configured with an audit destination, it fails closed
with HTTP 503 if the audit file cannot be verified or written. This prevents
serving dashboard API data while the configured security trail is unavailable.

Local API-key and session create, revoke, and role-change operations also
roll back their corresponding store update if appending the required audit
event fails. This avoids reporting a failed CLI operation after silently
committing an unaudited credential change.
The legacy Python handler factory remains configurable; applications that
construct handlers directly can pass audit_file explicitly.


## Credential-store durability and recovery

The local API-key and session JSON stores are written through same-directory
temporary files, flushed and fsynced before atomic replacement, and assigned
owner-only permissions (0600 on POSIX). Where the platform supports opening
directories, the parent directory is fsynced after the directory entry changes.
This improves crash durability but cannot guarantee identical semantics on all
filesystems or network mounts.

Store reads reject symbolic-link targets. Writes use atomic replacement rather
than editing the existing JSON in place. A failure before replacement leaves
the prior complete store intact; temporary files are cleaned up. Initial API
key-store creation uses an exclusive hard link so it cannot silently overwrite
a store created concurrently.

These protections do not provide a cross-process transaction lock. Multiple
independent writers sharing the same key/session store are not supported.
Keep the stores on a local filesystem with restricted parent-directory access,
and maintain protected backups. A failed write must be treated as an operation
failure; do not manually edit credential JSON to recover a partially written
store. Restore a known-good protected backup if the existing store fails
validation.


## Multi-process transaction isolation

API-key and session store operations take an advisory lock on a sibling lock file for the full read/modify/write transaction. Audit verification, reading, and appending use the same locking discipline, preventing cooperating local processes from overwriting committed updates or allocating duplicate audit sequence numbers. Lock files are owner-only on POSIX and symbolic-link lock targets are rejected.

The lock is advisory and every writer must follow this protocol. It is intended for local filesystems with working OS file-lock semantics, not NFS, cloud-synced folders, or multi-host storage. A process crash releases the OS lock; an incomplete audit record remains an integrity failure and is never automatically repaired. Lock files may remain on disk.

Session creation acquires the API-key store lock before the session-store lock
and holds both through publication (and any configured audit append). API-key
revocation and role changes use the same parent-store lock. Therefore session
creation and parent-key lifecycle changes have a defined order: if creation
gets the lock first, it completes before the revoke/role change; if the
lifecycle change gets it first, creation observes the changed or revoked key
and is denied. No session is issued from a stale parent-key snapshot. This
cross-store order is always API-key store then session store; code must not
introduce the reverse order.

Authentication is snapshot-based rather than request-cancellation:
API-key authentication is authorized against its locked store snapshot.
Session authentication acquires the parent API-key lock first and then the
session-store lock, reading both stores while those locks are held. This gives
the decision one consistent cross-store snapshot and uses the same lock order
as session creation. Session revocation or parent-key revocation/role changes
must wait for an authentication already holding that snapshot; if the
authentication gets the locks first, it may complete before the change.
Changes committed after that authorization point do not retroactively cancel
an already-authorized in-flight HTTP request, but subsequent authentications
observe the change. Session scope equality with the parent key is required
within the same snapshot.


## Transaction boundaries and crash recovery

Credential-store replacement and audit append are two separate filesystem
operations. Advisory locks serialize cooperating processes, but they do not
make the credential JSON file and the audit JSONL file one atomic transaction.
The normal error path attempts to restore the previous credential-store
snapshot when the required audit append raises an exception. Regression tests
cover this rollback for API-key create/revoke/role-change and session
create/revoke operations.

There remains an unavoidable crash window after the credential store has been
atomically replaced and before its audit event has been durably appended. A
power loss, process termination, or machine crash in that interval can leave a
credential-store change without its corresponding audit event. The current
format has no transaction journal or cross-file commit protocol, so startup
cannot reliably distinguish that case from an intentional pre-existing state.
It does not automatically infer, reconstruct, or rewrite missing audit events.

If an operation reports an audit failure, or an abrupt termination is
suspected during a credential mutation, stop using the affected local
credential stores until an operator compares them with a known-good protected
backup and the verified audit history. Restore a consistent protected
snapshot using an approved operational procedure; do not manually append
invented audit events or recompute the hash chain. If the audit chain itself
fails verification, all audit-derived security analysis remains fail-closed.

The atomic store writer also treats a file fsync failure before replacement as
a failed write and preserves the previous complete file; this path is covered
by failure-injection tests. These guarantees are local-filesystem best effort,
not an ACID transaction, distributed transaction, or universal power-loss
guarantee. A future journal protocol requires its own versioned design,
recovery semantics, threat review, and crash-point tests before being claimed
as supported.


## Fail-closed quarantine after rollback failure

A handled audit-append failure normally triggers restoration of the previous
credential-store snapshot. If that restoration itself fails, the store is
marked with a sibling `.<store-name>.recovery-required` file created
exclusively with owner-only permissions (0600 on POSIX). Subsequent store
reads and writes reject the store while this marker exists, including
authentication attempts. A marker symlink is also treated as a quarantine
condition.

This marker is a fail-closed operational guard, not a transaction journal and
not proof that the store or audit history is consistent. Do not delete it
merely to resume service. An operator must first compare the store and
verified audit history with a known-good protected backup, restore a consistent
snapshot, and follow the deployment's recovery approval process. Only then
may the marker be cleared. If marker creation itself fails because of a
filesystem error or hostile directory permissions, the operation still raises
an explicit rollback-failure error; the operator must treat the store as
untrusted and take it out of service manually.

The marker handles a detected rollback failure in a running process. It does
not close the abrupt-crash window between store replacement and audit append.
That still requires a separately designed and tested transaction journal.


## Pending credential transaction guard

For API-key and session mutations that require an audit event, the store now
creates a sibling `.<store-name>.transaction-pending` marker before replacing
the credential JSON. The marker is created exclusively, written with a random
transaction identifier and event type (no credential material), fsynced, and
the parent directory is fsynced where supported. The same transaction
identifier is included in the corresponding audit event details.

Only after the audit append returns successfully is the pending marker removed.
Every normal credential-store read checks both the rollback-failure marker and
the pending-transaction marker. Therefore, if the process exits after writing
the marker but before completing the audit append and clearing the marker,
subsequent authentication, listing, and mutation attempts fail closed. A
successful audited mutation clears the marker.

If the audit append raises, the code attempts to restore the previous store
snapshot, but deliberately leaves the pending marker in place even when that
rollback succeeds. An append error can occur after a complete event has been
written but before its fsync reports success; automatically deciding whether
the audit event committed would risk silently accepting an inconsistent pair.
The store therefore remains unavailable pending operator review. If rollback
also fails, the separate recovery-required marker is written as an additional
quarantine signal.

The pending marker is a durable interruption guard, **not** a write-ahead log,
not a cross-file atomic transaction, and not an automatic recovery engine. It
does not decide whether to replay or undo a mutation. Do not delete it merely
to restore service. An operator must compare the credential store, the
transaction identifier in any verified audit event, and a known-good protected
backup, then restore a consistent snapshot under the deployment's recovery
approval process before clearing the marker. Never reconstruct or rewrite the
audit hash chain. A hostile actor with write access to the store directory may
still remove or forge marker files; restrictive directory permissions and
protected backups remain essential.



## Operator inspection of pending credential transactions

Use the read-only inspection command before planning any recovery:

    a-eval credential-recovery inspect --kind api-key --store .a-eval/api-keys.json
    a-eval credential-recovery inspect --kind session --store .a-eval/sessions.json

The command reads the pending marker and verifies the complete audit hash
chain before correlating the marker's transaction identifier. It reports
whether exactly one matching event exists, no event exists, multiple events
exist, the event type differs, the audit chain is invalid, the marker is
malformed, or the store is missing. A recovery-required marker takes
precedence as an unresolved quarantine condition. The output is an allowlist
of operational status fields; it never returns marker contents, credentials,
token digests, or store records.

Inspection is strictly read-only: it does not clear markers, alter credential
stores, append audit events, restore backups, or infer whether a transaction
should be committed or rolled back. A matching audit event is evidence of an
event with the same transaction identifier, not proof that the current store
contents are correct. A missing event is not permission to invent one.

Do not resume service based only on this report. Keep the store quarantined
until a separately approved recovery procedure validates a protected backup,
compares the complete audit history, restores a consistent snapshot, records
the operator action, and only then releases the guard. No marker-clear command
is provided. Audit-chain corruption remains fail-closed and must never be
repaired by rewriting or recomputing the chain.


## Operator-approved credential-store restore

After running the read-only inspection command, an operator may restore a
known-good protected backup with an explicit transaction ID, an
independently trusted digest, and confirmation:

    a-eval credential-recovery restore --kind api-key \
      --store .a-eval/api-keys.json --backup /secure-backups/api-keys.json \
      --expected-transaction-id TRANSACTION_ID \
      --expected-backup-sha256 TRUSTED_DIGEST_FROM_PROTECTED_MANIFEST \
      --actor incident-operator --confirm-restore

Use `--kind session` and the corresponding session paths for session stores.
The command refuses to proceed without the explicit confirmation flag, a
matching pending transaction marker, the exact expected transaction ID, a
valid independently obtained 64-character lowercase SHA-256 digest, a
non-symlink regular backup, a valid store schema, and a fully verified audit
chain. It hashes the exact opened backup bytes and compares the digest before
parsing backup JSON or replacing the live store. Missing, malformed, and
mismatched digests fail closed without changing the live store or audit log.
Backups larger than 16 MiB are rejected. Duplicate JSON keys, invalid
constants, unsupported schemas, and malformed records are rejected.

The expected digest must come from a trust source independent of the backup,
such as a separately protected inventory or signed manifest verified with a
separately trusted key. Do not calculate the expected digest from the
candidate backup at restore time or store it beside the backup under the same
write permissions. See [Credential Backup Recovery](credential-backup-recovery.md)
for the operator workflow and threat-model limits.

Before recovery, the command also rejects path-name collisions and existing hard-link aliases among the live store, backup, and audit log (using filesystem device/inode identity). This prevents distinct path strings from silently referring to the same existing file. It is not protection against a hostile process that can replace parent-directory entries between validation and later opens; keep the containing directories writable only by the trusted operator/service account and do not treat this as a defense against a compromised filesystem namespace.

The restore replaces the complete selected store; it does not merge records
or infer which individual credentials should survive. Operators must choose
a protected backup whose point-in-time contents are appropriate for the
incident. The store remains guarded while the replacement is written. A
`credential_store.recovered` event containing only store type, transaction
identifier, operator attribution, recovery action, normalized backup
fingerprint, and the independently trusted raw-byte SHA-256 digest is appended to the verified audit chain before pending/quarantine
markers are removed. If audit append or marker release fails, remaining
markers continue to block normal store use. Retrying the same recovery is
idempotent when the already-recorded event identifies the same backup.

The actor value is attribution, not authentication or proof of approval.
Enforce operator authorization and backup access controls outside this CLI.
This procedure does not restore or rewrite the audit log, and it refuses an
invalid audit chain. It is not a cross-file ACID transaction: a crash after
store replacement but before audit append leaves the store guarded by its
marker; a crash after audit append but before marker removal can safely retry
the same backup. Protect the backup directory and audit file independently.



### Recovery-marker release failures

Recovery release first establishes the separate quarantine marker, then removes
and synchronizes the pending marker, and only then removes and synchronizes the
quarantine marker. If a marker unlink or its parent-directory fsync reports an
error, the restore operation does not report success and attempts to recreate
the pending marker (and quarantine marker when needed). API-key/session reads
and authentication therefore remain blocked in the handled failure cases, and
the operator can retry the same restore; an already-recorded recovery audit
event is not duplicated and the same backup fingerprint is still required.

This is failure containment for observable local filesystem errors, not a
claim that a process can make marker deletion atomic with directory fsync or
survive every power-loss timing. If the filesystem cannot create or durably
synchronize the guard after a release error, take the service out of use
manually and follow the protected-backup recovery procedure. Filesystem and
operating-system durability semantics remain platform dependent.


### Abrupt process termination and orphaned temporary files

Crash-point tests terminate a separate process without running Python cleanup before atomic replacement, after replacement but before parent-directory fsync, and after directory synchronization but before the recovery audit append. Both API-key and session authentication remain blocked by the durable pending marker; a retry with the same protected backup completes recovery. The tests also verify that the operating-system advisory lock is released when the process exits.

A hard exit before replacement may leave a same-directory file matching the store-specific restore temporary-file prefix. Such files are not automatically deleted: an operator must first stop writers, verify the exact target store and directory, inspect the orphan's ownership/content/age, and preserve evidence when incident handling requires it. Delete only a positively identified temporary file after confirming no live process can own it; never bulk-delete matching files or treat an orphan as a valid backup. A crash after replacement but before directory fsync leaves persistence uncertain across power loss or filesystem failure; the pending marker keeps the store unavailable and requires the documented operator restore procedure. These tests model process termination, not physical power loss, controller-cache loss, or every filesystem's durability semantics.


### Audited mutation marker-release durability

A successful audit append is not sufficient to release a credential store if the pending-marker directory update cannot be confirmed. Marker release now first creates and synchronizes a separate recovery-required guard, then removes and synchronizes the pending marker, and only then removes and synchronizes the second guard. If any step reports an error, the implementation attempts to restore the original pending marker and retain the quarantine marker. Tests inject directory-fsync failures at each of the three release boundaries for both API-key and session mutations and verify authentication remains blocked. This is fail-closed handling for observable errors; it does not make filesystem operations atomic or provide universal power-loss guarantees.
