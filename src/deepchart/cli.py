"""1-command CLI for DeepChart by CVIL (`deepchart extract plot.png --format csv`)."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from deepchart.client import DeepChart
from deepchart.errors import DeepChartError, RateLimitError


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="deepchart",
        description="DeepChart by CVIL — extract calibrated numeric data from chart images ($0.003/img, keyless 20/day).",
    )
    parser.add_argument("--api-key", default=None, help="CVIL DeepChart API key (or set DEEPCHART_API_KEY).")
    parser.add_argument("--base-url", default=None, help="Override API base URL (default: https://api.cvil.ai).")
    sub = parser.add_subparsers(dest="command", required=True)

    p_ext = sub.add_parser("extract", help="Extract chart data from a local image file or public URL.")
    p_ext.add_argument("source", help="Path to PNG/JPEG/WebP file or public HTTP(S) image URL.")
    p_ext.add_argument(
        "--format",
        choices=("csv", "markdown", "json", "table"),
        default="csv",
        help="Output format printed to stdout (default: csv).",
    )
    p_ext.add_argument("--audit", action="store_true", help="Include axis calibration and stroke provenance.")
    p_ext.add_argument("-o", "--output", type=Path, default=None, help="Optional output file path.")

    p_pdf = sub.add_parser("extract-pdf", help="Detect and extract all charts from PDF pages.")
    p_pdf.add_argument("source", help="Path to PDF file or public HTTP(S) PDF URL.")
    p_pdf.add_argument("--pages", default=None, help="1-indexed page selection (e.g. '1', '1-3', '1,4').")
    p_pdf.add_argument(
        "--format",
        choices=("markdown", "json", "csv"),
        default="markdown",
        help="Output format printed to stdout (default: markdown).",
    )
    p_pdf.add_argument("--audit", action="store_true", help="Include axis calibration and stroke provenance.")
    p_pdf.add_argument("--html", action="store_true", help="Include ParseBench-2 HTML table output.")
    p_pdf.add_argument("-o", "--output", type=Path, default=None, help="Optional output file path.")

    sub.add_parser("usage", help="Check remaining keyless or API-key chart extraction quota.")

    p_reg = sub.add_parser("register", help="Obtain a free API key (100 charts/month, valid email required, no credit card).")
    p_reg.add_argument("--email", default=None, help="Optional operator email.")
    p_reg.add_argument("--label", default="deepchart-cli", help="Human-readable label for the key.")

    args = parser.parse_args(argv)
    try:
        with DeepChart(api_key=args.api_key, base_url=args.base_url) as client:
            if args.command == "extract":
                res = client.extract(args.source, include_audit=args.audit)
                if res.status != "ok":
                    msg = (res.error or {}).get("message") or f"Extraction returned status={res.status}."
                    print(f"Error ({res.status}, billed_images=0): {msg}", file=sys.stderr)
                    return 2
                if args.format == "csv":
                    out_text = res.csv or ""
                elif args.format == "markdown":
                    out_text = (res.markdown or "") + "\n"
                elif args.format == "table":
                    out_text = json.dumps(res.table.model_dump() if res.table else {}, indent=2) + "\n"
                else:
                    out_text = json.dumps(res.model_dump(exclude_none=True), indent=2) + "\n"

                if args.output:
                    args.output.write_text(out_text, encoding="utf-8")
                    print(
                        f"Wrote {args.output} ({len(res.series)} series, {res.meta.latency_ms} ms, "
                        f"remaining_quota={res.meta.remaining_quota})",
                        file=sys.stderr,
                    )
                else:
                    sys.stdout.write(out_text)
                return 0

            if args.command == "extract-pdf":
                res = client.extract_pdf(
                    args.source, pages=args.pages, include_audit=args.audit, include_html=args.html
                )
                if res.status != "ok":
                    msg = (res.error or {}).get("message") or f"PDF extraction returned status={res.status}."
                    print(f"Error ({res.status}, billed_images=0): {msg}", file=sys.stderr)
                    return 2
                if args.format == "markdown":
                    out_text = (res.markdown or "") + "\n"
                elif args.format == "csv":
                    parts = [
                        f"# Page {c.page} Chart {c.chart_index + 1}"
                        + (f" ({c.figure_title})" if c.figure_title else "")
                        + "\n"
                        + (c.csv or "")
                        for c in res.charts
                        if c.status == "ok" and c.csv
                    ]
                    out_text = "\n".join(parts)
                else:
                    out_text = json.dumps(res.model_dump(exclude_none=True), indent=2) + "\n"
                if args.output:
                    args.output.write_text(out_text, encoding="utf-8")
                    print(
                        f"Wrote {args.output} ({res.meta.charts_extracted} charts across pages {res.meta.pages_processed}, "
                        f"{res.meta.latency_ms} ms, remaining_quota={res.meta.remaining_quota})",
                        file=sys.stderr,
                    )
                else:
                    sys.stdout.write(out_text)
                return 0

            if args.command == "usage":
                u = client.usage()
                print(json.dumps(u.model_dump(), indent=2))
                return 0

            if args.command == "register":
                reg = client.register(email=args.email, label=args.label, agent_name="deepchart-cli")
                print(json.dumps(reg.model_dump(), indent=2))
                return 0
    except RateLimitError as exc:
        print(f"Rate limit exceeded ({exc.code}): {exc.message}", file=sys.stderr)
        if exc.auth_md_url:
            print(f"Free 100 charts/month signup: {exc.auth_md_url}", file=sys.stderr)
        return 3
    except DeepChartError as exc:
        print(f"DeepChart error ({exc.code}): {exc.message}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
