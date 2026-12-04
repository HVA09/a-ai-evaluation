# Dataset versioning and comparison

Datasets support the original JSON array format and a versioned envelope. The array
format remains supported for existing fixtures and CLI workflows.

## Versioned JSON format

```json
{
  "schema_version": "1.0",
  "dataset_id": "support-quality",
  "version": "2.1",
  "cases": [{"case_id": "greeting-1", "prompt": "Say hello", "expected": "Hello", "tags": ["format"], "metadata": {"suite": "smoke"}}]
}
```

`dataset_id` identifies a logical suite; `version` is a caller-assigned release label.
Both are required together. Versions are labels, not inferred ordering or immutable
registry entries. The evaluator does not invent historical versions.

## Fingerprints and diffs

`load_dataset(path)` returns a `DatasetSnapshot` with an ordered SHA-256 fingerprint
over canonical case content. JSON object key order and whitespace do not affect the
fingerprint; case order and case content do. Duplicate case IDs are rejected.

`compare_datasets(before, after)` reports added, removed, changed, and unchanged case
IDs, plus both snapshots metadata and fingerprints. Comparisons across different
non-empty dataset IDs are rejected. This is a structural content diff, not a semantic
assessment of prompt quality.

## Report provenance

Pass the snapshot to `build_report`, `build_comparison_report`, `write_json_report`,
or `write_comparison_report` using the `dataset=` keyword. Reports include dataset ID,
version, fingerprint, and case count. This is additive; report `schema_version` remains
`1.0`. Existing consumers that ignore unknown object fields remain compatible.

Legacy array datasets have no declared identity or version. Their content fingerprint
is still available, but no historical version or dataset ID is fabricated.

## Immutable local dataset registry

A local registry stores each declared dataset version once, keyed by
`dataset_id/version`. Registration is immutable: an existing version cannot be
replaced, even if the new content differs. Each registry record stores the
canonical dataset payload, registration timestamp, and SHA-256 fingerprint.
Loading a version recalculates the fingerprint and rejects tampered content.

Python API:

```python
from a_ai_evaluation import (
    register_dataset,
    load_registered_dataset,
    list_registered_datasets,
    diff_registered_datasets,
)
from a_ai_evaluation.dataset import load_dataset

snapshot = load_dataset("datasets/support-v2.json")
register_dataset(snapshot, ".a-eval/datasets")
restored = load_registered_dataset("support-quality", "2.0", ".a-eval/datasets")
versions = list_registered_datasets(".a-eval/datasets")
changes = diff_registered_datasets(
    "support-quality", "1.0", "2.0", ".a-eval/datasets"
)
```

CLI:

```bash
a-eval datasets --store .a-eval/datasets register datasets/support-v2.json
a-eval datasets --store .a-eval/datasets list
a-eval datasets --store .a-eval/datasets show support-quality 2.0
a-eval datasets --store .a-eval/datasets diff support-quality 1.0 2.0
```

The registry accepts versioned dataset files only; legacy arrays remain valid
for direct evaluation but have no fabricated identity or version. Dataset and
version labels are restricted to safe path characters. The registry is local
filesystem storage, not a distributed database or remote synchronization service.
