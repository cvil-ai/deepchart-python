"""Thin local stdio MCP server (`deepchart-mcp`) supporting local disk file paths + URLs."""
from __future__ import annotations

import base64
import json
import os
from pathlib import Path
import sys
from typing import Any

from deepchart.client import DeepChart
from deepchart.errors import DeepChartError

_ALLOWED_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}
_ALLOWED_PDF_EXTS = {".pdf"}
_MAX_IMAGE_BYTES = 10 * 1024 * 1024  # 10 MiB
_MAX_PDF_BYTES = 25 * 1024 * 1024  # 25 MiB
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_JPEG_MAGIC = b"\xff\xd8\xff"
_PDF_MAGIC = b"%PDF-"

TOOLS = [
    {
        "name": "extract_chart",
        "description": (
            "Extract calibrated numeric (x, y) series, Markdown table, and CSV from a chart image "
            "(local file path, HTTP(S) URL, or base64) using DeepChart by CVIL ($0.003/image, keyless 20/day)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "image_path": {"type": "string", "description": "Local disk path to a PNG/JPEG/WebP chart."},
                "image_url": {"type": "string", "description": "Public HTTP(S) URL of a chart image."},
                "image_base64": {"type": "string", "description": "Base64-encoded chart image bytes."},
                "include_audit": {"type": "boolean", "default": False},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "extract_chart_to_csv",
        "description": "Convert a local or remote chart image directly to RFC-4180 CSV.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "image_path": {"type": "string", "description": "Local disk path to a PNG/JPEG/WebP chart."},
                "image_url": {"type": "string", "description": "Public HTTP(S) URL of a chart image."},
                "image_base64": {"type": "string", "description": "Base64-encoded chart image bytes."},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "extract_charts_from_pdf",
        "description": (
            "Detect and extract all line/combo charts from selected pages of a local or remote PDF "
            "(ParseBench-2 #2 pipeline, $0.003/extracted chart, $0 on chartless pages)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "pdf_path": {"type": "string", "description": "Local disk path to a PDF document."},
                "pdf_url": {"type": "string", "description": "Public HTTP(S) URL of a PDF document."},
                "pdf_base64": {"type": "string", "description": "Base64-encoded PDF bytes."},
                "pages": {"type": "string", "description": "Optional 1-indexed page selection (e.g. '1-3')."},
                "include_audit": {"type": "boolean", "default": False},
                "include_html": {"type": "boolean", "default": False},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "get_deepchart_quota",
        "description": "Check remaining keyless or API-key DeepChart extraction quota and pricing.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
]


def _validate_local_file(raw_path: str, *, kind: str) -> Path:
    """Validate a local image/PDF path before reading or uploading any bytes."""
    candidate = Path(str(raw_path)).expanduser()
    resolved = candidate.resolve(strict=True)
    if not resolved.is_file():
        raise ValueError(f"Path is not a regular file: {raw_path}")

    allowed_dirs_env = os.environ.get("DEEPCHART_MCP_ALLOWED_DIRS", "").strip()
    if allowed_dirs_env:
        roots = [Path(entry).expanduser().resolve() for entry in allowed_dirs_env.split(os.pathsep) if entry.strip()]
        if not any(resolved.is_relative_to(root) for root in roots):
            raise ValueError(f"Path is outside DEEPCHART_MCP_ALLOWED_DIRS: {resolved}")

    suffix = resolved.suffix.lower()
    if kind == "image":
        if suffix not in _ALLOWED_IMAGE_EXTS:
            raise ValueError(f"Unsupported image extension '{suffix}'. Allowed: PNG, JPEG, WebP.")
        max_bytes = _MAX_IMAGE_BYTES
    elif kind == "pdf":
        if suffix not in _ALLOWED_PDF_EXTS:
            raise ValueError(f"Unsupported PDF extension '{suffix}'. Allowed: .pdf.")
        max_bytes = _MAX_PDF_BYTES
    else:
        raise ValueError(f"Unknown file kind: {kind}")

    size = resolved.stat().st_size
    if size <= 0:
        raise ValueError(f"File is empty: {resolved.name}")
    if size > max_bytes:
        raise ValueError(f"File exceeds maximum size ({max_bytes // (1024 * 1024)} MiB): {resolved.name}")

    with resolved.open("rb") as fh:
        head = fh.read(12)
    if kind == "image":
        is_png = head.startswith(_PNG_MAGIC)
        is_jpeg = head.startswith(_JPEG_MAGIC)
        is_webp = len(head) >= 12 and head[:4] == b"RIFF" and head[8:12] == b"WEBP"
        if not (is_png or is_jpeg or is_webp):
            raise ValueError(f"File does not have valid PNG/JPEG/WebP magic bytes: {resolved.name}")
    else:
        if not head.startswith(_PDF_MAGIC):
            raise ValueError(f"File does not have valid PDF magic bytes: {resolved.name}")

    return resolved


def _resolve_source(args: dict[str, Any]) -> Any:
    if args.get("image_path"):
        return _validate_local_file(str(args["image_path"]), kind="image")
    if args.get("image_url"):
        return str(args["image_url"])
    if args.get("image_base64"):
        raw = str(args["image_base64"])
        if raw.lower().startswith("data:") and "," in raw:
            raw = raw.split(",", 1)[1]
        return base64.b64decode(raw)
    raise ValueError("Provide one of 'image_path', 'image_url', or 'image_base64'.")


def handle_message(msg: dict[str, Any], client: DeepChart) -> dict[str, Any] | None:
    req_id = msg.get("id")
    method = msg.get("method")
    params = msg.get("params") or {}
    if req_id is None:
        return None
    if method == "initialize":
        proto = params.get("protocolVersion") or "2025-11-25"
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": proto,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "ai.cvil/deepchart-stdio", "version": "0.2.1"},
            },
        }
    if method == "ping":
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}}
    if method == "tools/call":
        name = params.get("name")
        args = params.get("arguments") or {}
        try:
            if name == "get_deepchart_quota":
                u = client.usage()
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [{"type": "text", "text": json.dumps(u.model_dump(), indent=2)}],
                        "structuredContent": u.model_dump(),
                        "isError": False,
                    },
                }
            if name == "extract_charts_from_pdf":
                if args.get("pdf_path"):
                    pdf_src: Any = _validate_local_file(str(args["pdf_path"]), kind="pdf")
                elif args.get("pdf_url"):
                    pdf_src = str(args["pdf_url"])
                elif args.get("pdf_base64"):
                    raw_b64 = str(args["pdf_base64"])
                    if raw_b64.lower().startswith("data:") and "," in raw_b64:
                        raw_b64 = raw_b64.split(",", 1)[1]
                    pdf_src = base64.b64decode(raw_b64)
                else:
                    raise ValueError("Provide one of 'pdf_path', 'pdf_url', or 'pdf_base64'.")
                pdf_res = client.extract_pdf(
                    pdf_src,
                    pages=args.get("pages"),
                    include_audit=bool(args.get("include_audit", False)),
                    include_html=bool(args.get("include_html", False)),
                )
                if pdf_res.status != "ok":
                    return {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {
                            "content": [{"type": "text", "text": f"PDF extraction status={pdf_res.status} (billed_images=0)"}],
                            "structuredContent": pdf_res.model_dump(exclude_none=True),
                            "isError": True,
                        },
                    }
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [{"type": "text", "text": pdf_res.markdown or json.dumps(pdf_res.model_dump(exclude_none=True))}],
                        "structuredContent": pdf_res.model_dump(exclude_none=True),
                        "isError": False,
                    },
                }
            if name in ("extract_chart", "extract_chart_to_csv"):
                src = _resolve_source(args)
                res = client.extract(src, include_audit=bool(args.get("include_audit", False)))
                if res.status != "ok":
                    return {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {
                            "content": [{"type": "text", "text": f"Extraction status={res.status} (billed_images=0)"}],
                            "isError": True,
                        },
                    }
                text = (res.csv or "") if name == "extract_chart_to_csv" else (res.markdown or res.csv or "")
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [{"type": "text", "text": text}],
                        "structuredContent": res.model_dump(exclude_none=True),
                        "isError": False,
                    },
                }
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"content": [{"type": "text", "text": f"Unknown tool: {name}"}], "isError": True},
            }
        except (DeepChartError, ValueError, OSError) as exc:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"content": [{"type": "text", "text": str(exc)}], "isError": True},
            }
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Method not found: {method}"}}


def main() -> int:
    with DeepChart() as client:
        for line in sys.stdin:
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                continue
            resp = handle_message(msg, client)
            if resp is not None:
                sys.stdout.write(json.dumps(resp) + "\n")
                sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
