"""S5-R01-T1: validate release inventory references without asserting readiness.

Usage: python scripts/audit_s5_release_scope.py
This is a static inventory check, not proof that the app works on hardware.
"""

import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_INVENTORY = ROOT / "docs/sprint5/S5-R01-T1-release-candidate-scope.csv"
REQUIRED = {
    "Requirement",
    "Feature",
    "Proposed owner",
    "Source",
    "Implementation files",
    "Automated test files",
    "Code status",
    "Test status",
    "Release decision",
    "Notes",
}


def audit(path: Path, root: Path = ROOT) -> list[str]:
    """Return actionable inventory errors, preserving honest unverified statuses."""
    problems: list[str] = []
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames or not REQUIRED.issubset(reader.fieldnames):
            return ["Inventory is missing required columns"]
        rows = list(reader)
    if not rows:
        return ["Inventory contains no release features"]
    seen: set[str] = set()
    for line, row in enumerate(rows, start=2):
        requirement = row["Requirement"].strip()
        if not requirement or requirement in seen:
            problems.append(
                f"Line {line}: blank or duplicate requirement: {requirement!r}"
            )
        seen.add(requirement)
        for field in (
            "Feature",
            "Proposed owner",
            "Code status",
            "Test status",
            "Release decision",
        ):
            if not row[field] or not row[field].strip():
                problems.append(f"Line {line}: missing {field}")
        for field in ("Source", "Implementation files", "Automated test files"):
            for reference in row[field].split(";") if row[field] else []:
                reference = reference.strip()
                if not reference:
                    problems.append(f"Line {line}: empty path in {field}")
                elif Path(reference).is_absolute() or ".." in Path(reference).parts:
                    problems.append(f"Line {line}: unsafe path {reference}")
                elif not (root / reference).is_file():
                    problems.append(f"Line {line}: missing {field}: {reference}")
    return problems


def main() -> int:
    errors = audit(DEFAULT_INVENTORY)
    if errors:
        for error in errors:
            print(f"ERROR: {error}", file=sys.stderr)
        return 1
    with DEFAULT_INVENTORY.open(encoding="utf-8", newline="") as handle:
        count = sum(1 for _ in csv.DictReader(handle))
    print(f"Release scope inventory: {count} rows; all references and fields present.")
    print("Owner sign-offs, test execution and release decisions still require review.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
