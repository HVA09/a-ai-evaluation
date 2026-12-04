"""Command-line entry point for validating evaluation datasets."""

from __future__ import annotations

import argparse
from pathlib import Path

from .dataset import load_dataset


def validate_dataset(path: Path) -> int:
    """Validate a legacy or versioned dataset and return its case count."""
    return len(load_dataset(path).cases)


def main() -> None:
    parser = argparse.ArgumentParser(prog="a-eval")
    parser.add_argument("dataset", type=Path, help="JSON dataset to validate")
    args = parser.parse_args()
    count = validate_dataset(args.dataset)
    print(f"Valid dataset: {count} case(s)")


if __name__ == "__main__":
    main()
