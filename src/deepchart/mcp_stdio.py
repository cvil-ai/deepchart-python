"""Thin local stdio MCP server (`deepchart-mcp`) supporting local disk file paths + URLs."""
from __future__ import annotations

import base64
import json
from pathlib import Path
import sys
from typing import Any

from deepchart.client import DeepChart
from deepchart.errors import DeepChartError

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
        "name": "get_deepchart_quota",
        "description": "Check remaining keyless or API-key DeepChart extraction quota and pricing.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
]


def _resolve_source(args: dict[str, Any]) -> Any:
    if args.get("image_path"):
        return Path(str(args["image_path"]))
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
                "serverInfo": {"name": "ai.cvil/deepchart-stdio", "version": "0.1.0"},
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
