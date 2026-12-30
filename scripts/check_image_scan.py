"""Fail the image gate on any critical or fixable high vulnerability.

Unfixed high findings are printed and retained for explicit release review.
Report or scanner failure never silently passes.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path


def evaluate(report: dict) -> tuple[int, int]:
    if not isinstance(report.get("Results"), list) or not report["Results"]:
        raise ValueError("Missing or empty scan results")
    blocked = unfixed_high = 0
    for result in report["Results"]:
        findings = result.get("Vulnerabilities") or []
        for vulnerability in findings:
            severity = vulnerability["Severity"].upper()
            fixed = bool(vulnerability.get("FixedVersion"))
            if severity == "CRITICAL" or (severity == "HIGH" and fixed):
                blocked += 1
                disposition = "BLOCK"
            elif severity == "HIGH":
                unfixed_high += 1
                disposition = "REVIEW"
            else:
                continue
            print(
                disposition, severity, vulnerability["VulnerabilityID"], vulnerability["PkgName"],
                "installed=" + str(vulnerability.get("InstalledVersion", "?")),
                "fixed=" + str(vulnerability.get("FixedVersion", "")),
                "target=" + str(result.get("Target", "?")),
            )
    return blocked, unfixed_high


def main() -> int:
    if len(sys.argv) != 2:
        raise SystemExit("Usage: check_image_scan.py REPORT.json")
    report = json.loads(Path(sys.argv[1]).read_text())
    blocked, unfixed_high = evaluate(report)
    print(f"Blocked findings: {blocked}; unfixed HIGH requiring review: {unfixed_high}")
    return int(blocked > 0)


if __name__ == "__main__":
    raise SystemExit(main())
