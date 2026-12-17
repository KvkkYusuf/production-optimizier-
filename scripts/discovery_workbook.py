"""CLI tool to export and safely extract/audit Phase 1 Excel discovery workbooks."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_SRC = REPO_ROOT / "backend" / "src"
if str(BACKEND_SRC) not in sys.path:
    sys.path.insert(0, str(BACKEND_SRC))

from carpet_planner.integrations.discovery_workbook import (
    export_discovery_workbook,
    extract_and_audit_workbook,
)
from carpet_planner.integrations.factory_data_audit import render_markdown_report
from carpet_planner.integrations.tabular_parser import ImportFileSecurityError


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Export or extract/audit Phase 1 Excel discovery workbooks."
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    export_parser = subparsers.add_parser(
        "export",
        help="Generate a blank, field-ready Excel discovery workbook.",
    )
    export_parser.add_argument(
        "--out",
        default="data/templates/factory-discovery-workbook.xlsx",
        help="Output .xlsx file path.",
    )
    export_parser.add_argument(
        "--data-dictionary",
        default="docs/discovery/data-dictionary.csv",
        help="Path to docs/discovery/data-dictionary.csv.",
    )

    audit_parser = subparsers.add_parser(
        "extract-and-audit",
        help="Safely extract sheets from a filled .xlsx workbook to CSV and run Phase 1 audit.",
    )
    audit_parser.add_argument(
        "--workbook",
        required=True,
        help="Path to filled .xlsx discovery workbook.",
    )
    audit_parser.add_argument(
        "--out-dir",
        required=True,
        help="Target directory for extracted CSV files (e.g. data/real/pilot).",
    )
    audit_parser.add_argument(
        "--markdown-out",
        default=None,
        help="Optional path to write the rendered Markdown data-quality report.",
    )
    audit_parser.add_argument(
        "--allow-unverified",
        action="store_true",
        help="Check schema/referential consistency without failing on verified=false rows.",
    )
    audit_parser.add_argument(
        "--json",
        action="store_true",
        help="Emit JSON output instead of Markdown report.",
    )

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "export":
        out_path = export_discovery_workbook(
            Path(args.out),
            data_dictionary_path=Path(args.data_dictionary),
        )
        print(f"Exported discovery workbook: {out_path.as_posix()}")
        return 0

    try:
        counts, report = extract_and_audit_workbook(
            Path(args.workbook),
            Path(args.out_dir),
            require_verified=not args.allow_unverified,
        )
    except ImportFileSecurityError as exc:
        print(f"Workbook security error [{exc.code}]: {exc.message}", file=sys.stderr)
        return 2

    markdown = render_markdown_report(report)
    if args.markdown_out:
        md_path = Path(args.markdown_out)
        md_path.parent.mkdir(parents=True, exist_ok=True)
        md_path.write_text(markdown, encoding="utf-8")

    if args.json:
        payload = report.to_dict()
        payload["extracted_rows"] = counts
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    else:
        print(markdown)

    return 0 if report.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
