"""List the SPEC.md requirements that no test mentions by ID.

    python scripts/requirement_coverage.py

A requirement counts as tested when its ID (for example ``PDF-002``) appears
in a Python test under ``tests/`` or a UI test under ``ui/src/__tests__/``.
That is a reminder, not proof: a test can name an ID without checking all of
it. Exits 0 either way; this is for reading, not a gate.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REQUIREMENT = re.compile(r"^- \*\*([A-Z0-9]+-\d{3})\*\*", re.M)


def main() -> int:
    spec_ids = REQUIREMENT.findall((ROOT / "SPEC.md").read_text("utf-8"))
    test_files = [*ROOT.glob("tests/**/*.py"), *ROOT.glob("ui/src/__tests__/**/*.ts*")]
    mentioned = set()
    for path in test_files:
        mentioned.update(re.findall(r"\b[A-Z0-9]+-\d{3}\b", path.read_text("utf-8", errors="ignore")))
    untested = [rid for rid in spec_ids if rid not in mentioned]
    print(f"{len(spec_ids) - len(untested)} of {len(spec_ids)} requirements are named in a test.")
    if untested:
        print("Not named in any test: " + ", ".join(untested))
    return 0


if __name__ == "__main__":
    sys.exit(main())
