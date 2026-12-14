# Credential Backup Digest Trust Model

## Required trust input

Every first restore requires `--expected-backup-sha256`: exactly 64 lowercase
hexadecimal characters representing SHA-256 of the **exact backup file bytes**.
The recovery code hashes the opened, descriptor-validated bytes and compares
them in constant time with the supplied value **before parsing the backup JSON
or replacing a credential store**. Missing, malformed, or mismatched digests
fail closed. A failed digest check leaves the live store, audit log, and
recovery markers unchanged.

The expected digest is a trust anchor only when its origin is independent of
the candidate backup. Calculating a digest from the backup at restore time and
immediately passing it back to the same command does not authenticate the
backup. Nor does storing the digest beside the backup in a location subject to
the same write access.

## Recommended operator workflow

1. At backup creation time, calculate SHA-256 over the finalized backup bytes
   in the trusted backup-producing environment.
2. Record the digest in a separately protected manifest or trusted inventory.
   Protect it with access controls independent of the backup object (for
   example, a separately administered immutable inventory, signed manifest
   verified with a separately trusted public key, or controlled operator
   record).
3. Transfer or retrieve the backup and its expected digest through separately
   protected channels. Verify the manifest/signature and backup identity before
   starting recovery.
4. Run the read-only transaction inspection command and follow the approved
   incident/change process. The actor label is attribution metadata, not
   authentication.
5. Supply the independently retrieved digest during restore:

   ```bash
   a-eval credential-recovery restore --kind api-key \
     --store .a-eval/api-keys.json \
     --backup /secure-backups/api-keys.json \
     --expected-transaction-id TRANSACTION_ID \
     --expected-backup-sha256 TRUSTED_DIGEST_FROM_PROTECTED_MANIFEST \
     --actor incident-operator --confirm-restore
   ```

   Use `--kind session` and the matching session store/backup paths for
   session recovery.

6. Preserve the protected manifest and recovery audit evidence with the
   incident record. Do not replace the trusted digest with a value calculated
   from a suspect or newly downloaded backup.

## What this protects—and what it does not

- The digest authenticates the exact backup bytes relative to the independent
  trust source. A changed backup, even if it remains valid JSON and conforms to
  the credential schema, is rejected when the original trusted digest is used.
- Strict JSON parsing, duplicate-key rejection, credential schema validation,
  no-follow descriptor reads, hard-link checks, size limits, atomic replacement,
  audit verification, and fail-closed recovery markers remain in force.
- The recovery audit event records both the normalized backup fingerprint and
  the trusted raw-byte SHA-256 used for the restore. A retry must present the
  same trusted digest.
- A recovery event written by an older version without
  `trusted_backup_sha256` cannot be retried automatically under this policy.
  Keep the store quarantined and require manual review; do not infer a trusted
  digest from the old normalized fingerprint.
- SHA-256 alone does not protect the trust source. If an attacker can alter both
  the backup and its independently stored digest, authenticity is lost. Use a
  signed manifest or access-controlled system whose trust boundary is separate
  from the backup storage.
- This mechanism does not provide backup encryption, key management, remote
  immutability, trusted timestamps, or protection against a compromised host
  that controls both the restore process and its trust source.
- The digest covers the exact file bytes; line-ending or whitespace changes
  require a newly issued trusted digest even when parsed JSON is equivalent.

Do not claim that a backup is authenticated unless the expected digest was
obtained and verified from the independent trusted source. See
[Security follow-up #2](https://github.com/HVA09/a-ai-evaluation/issues/2)
for the implementation acceptance criteria.
