"""Command-line entry point for validating evaluation datasets."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from .models import EvaluationCase


def validate_dataset(path: Path) -> int:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, list):
        raise ValueError("Dataset root must be a JSON array")
    for index, item in enumerate(payload):
        if not isinstance(item, dict):
            raise ValueError(f"Case at index {index} must be an object")
        EvaluationCase(
            case_id=item["case_id"],
            prompt=item["prompt"],
            expected=item.get("expected"),
            tags=tuple(item.get("tags", [])),
            metadata=item.get("metadata", {}),
        )
    return len(payload)


def main() -> None:
    parser = argparse.ArgumentParser(prog="a-eval")
    parser.add_argument("dataset", type=Path, help="JSON dataset to validate")
    args = parser.parse_args()
    count = validate_dataset(args.dataset)
    print(f"Valid dataset: {count} case(s)")


if __name__ == "__main__":
    main()
