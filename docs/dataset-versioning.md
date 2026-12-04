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