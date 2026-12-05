# Dashboard RBAC

The dashboard API supports three built-in roles. A role is stored with each
API key, and its exact scope set is validated whenever the key store is read.
The role does not grant capabilities beyond the scopes listed here.

| Role | Granted scopes | Intended use |
|---|---|---|
| viewer | overview:read, datasets:read, experiments:read | Inspect workspace state and saved runs |
| evaluator | All viewer scopes plus compare:read, rank:read, regression:read | Review evaluation results and compare runs |
| admin | All evaluator scopes plus keys:manage, sessions:manage | Full read access and local credential administration |

The HTTP API remains read-only. The keys:manage and sessions:manage
capabilities document administrative intent; key and session creation,
role changes, and revocation remain local CLI operations. No HTTP mutation
endpoints are added.

## Create keys by role

    a-eval dashboard-keys --store "$HOME/.config/a-eval/api-keys.json" create --name analyst-ui --role viewer
    a-eval dashboard-keys --store "$HOME/.config/a-eval/api-keys.json" create --name evaluation-worker --role evaluator
    a-eval dashboard-keys --store "$HOME/.config/a-eval/api-keys.json" create --name local-admin --role admin

A key may instead be created with explicit --scopes; such credentials are
labelled custom unless their scope set exactly matches a built-in role.
The --role and --scopes options are mutually exclusive.

List and change roles locally:

    a-eval dashboard-keys --store "$HOME/.config/a-eval/api-keys.json" list
    a-eval dashboard-keys --store "$HOME/.config/a-eval/api-keys.json" set-role KEY_ID evaluator

Changing a key's role replaces its scope set. Sessions issued under the old
scope set are rejected on their next authentication, so clients must obtain
new sessions after a role change. Revoking a parent key continues to revoke
all of its sessions.

## Compatibility and security

Existing key records without a role field are loaded as custom and retain
their existing scopes. New role-bearing records are rejected if their stored
scopes do not exactly match the role, preventing a modified JSON file from
silently escalating privileges. Custom keys remain limited to the supported
scope vocabulary. Secrets are still generated with high entropy, shown once,
and persisted only as SHA-256 digests.

The built-in role mapping is deliberately conservative: viewers cannot compare,
rank, or run regression checks; evaluators can perform all read-only analysis;
administrators receive those same read permissions plus the two explicit
administrative capability labels. Administration is local-only and does not
make the loopback HTTP API remotely accessible.


## Strict credential-store JSON parsing

API-key and session stores reject duplicate object keys at every nesting
level, as well as non-standard JSON constants. This avoids ambiguous
interpretation of credential identity, role, scopes, revocation state, and
session expiry when a store is manually edited or tampered with. A malformed
store fails closed; it must be restored from a verified protected backup
through the documented recovery procedure rather than edited in place.
