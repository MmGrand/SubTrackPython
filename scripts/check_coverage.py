"""Compare executed lines with the exact ST-14 thresholds before display rounding."""

import json
import sys
from pathlib import Path

DOMAIN = (
    "apps/subscriptions/schedule.py",
    "apps/subscriptions/fx.py",
    "apps/subscriptions/analytics.py",
    "apps/imports/detection.py",
)


def check(name: str, counts: dict[str, int], minimum: int) -> bool:
    hit, total = counts["covered_lines"], counts["num_statements"]
    if not total:
        raise SystemExit(f"{name}: no statements measured")
    print(f"{name}: {hit}/{total} ({hit / total:.2%}), minimum {minimum}%")
    return hit * 100 >= minimum * total


if __name__ == "__main__":
    report = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    if sys.argv[2:] == ["unit"]:
        files = {Path(path).as_posix(): data["summary"] for path, data in report["files"].items()}
        passed = [check(path, files[path], 85) for path in DOMAIN]
        sys.exit(0 if all(passed) else 1)
    if sys.argv[2:]:
        raise SystemExit("Pass a coverage JSON file and optionally 'unit'")
    sys.exit(0 if check("Overall", report["totals"], 75) else 1)
