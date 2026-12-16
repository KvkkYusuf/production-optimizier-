"""CLI tool to audit pilot factory CSV datasets against Phase 1 readiness criteria."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from carpet_planner.integrations.factory_data_audit import (
    audit_factory_data_dir,
    render_markdown_report,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Audit factory CSV files against Phase 1 discovery criteria."
    )
    parser.add_argument(
        "--data-dir",
        required=True,
        help="Path to the CSV directory to audit (e.g. data/demo or factory export folder).",
    )
    parser.add_argument(
        "--allow-unverified",
        action="store_true",
        help="Check schema/referential consistency without failing on verified=false rows.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit JSON output instead of Markdown report.",
    )
    parser.add_argument(
        "--markdown-out",
        default=None,
        help="Optional path to write the rendered Markdown data-quality report.",
    )
    args = parser.parse_args(argv)

    report = audit_factory_data_dir(
        Path(args.data_dir),
        require_verified=not args.allow_unverified,
    )
    markdown = render_markdown_report(report)

    if args.markdown_out:
        out_path = Path(args.markdown_out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(markdown, encoding="utf-8")

    if args.json:
        print(json.dumps(report.to_dict(), indent=2, ensure_ascii=False))
    else:
        print(markdown)

    return 0 if report.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
