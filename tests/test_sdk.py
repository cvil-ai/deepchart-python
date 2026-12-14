"""Standalone unit tests for the DeepChart Python SDK (zero monorepo dependencies)."""
from __future__ import annotations

import asyncio
import io
import json
from pathlib import Path

import httpx
import pytest

from deepchart import AsyncDeepChart, ChartNotFoundError, DeepChart, RateLimitError
from deepchart.mcp_stdio import handle_message


def _sample_ok_payload(auth_mode: str = "keyless", billed: int = 0, remaining: int = 19) -> dict:
    return {
        "id": "ext_sdktest01",
        "status": "ok",
        "chart_type": "2d_line_plot",
        "title": "Sample Chart",
        "axes": {
            "x": {"label": "Year", "scale": "linear", "calibrated": True, "range": [2024.0, 2025.0]},
            "y": {"label": "Value", "scale": "linear", "calibrated": True, "range": [10.0, 15.0]},
        },
        "series": [
            {
                "name": "Series A",
                "source": "native_stroke",
                "point_count": 2,
                "points": [{"x": 2024.0, "y": 10.0}, {"x": 2025.0, "y": 15.0}],
            }
        ],
        "table": {"columns": ["Year", "Series A"], "rows": [[2024.0, 10.0], [2025.0, 15.0]]},
        "csv": "Year,Series A\n2024,10\n2025,15\n",
        "markdown": "| Year | Series A |\n|---|---|\n| 2024 | 10 |\n| 2025 | 15 |",
        "audit": {
            "ours_ok": True,
            "gemini_ok": True,
            "native_stroke_ratio": 1.0,
            "series_sources": {"Series A": "native_stroke"},
            "warnings": [],
        },
        "meta": {
            "model_version": "deepchart-2026-12-09",
            "engine_commit": "7978a05",
            "latency_ms": 2100,
            "billed_images": billed,
            "unit_price_usd": 0.003,
            "auth_mode": auth_mode,
            "tier": "keyless" if auth_mode == "keyless" else "free",
            "remaining_quota": remaining,
            "cached": False,
            "image_sha256": "deadbeef",
            "image_width": 320,
            "image_height": 200,
        },
    }


def _tiny_png_bytes() -> bytes:
    # Minimal valid 1x1 PNG header + IHDR + IDAT + IEND bytes for mock transport upload test
    return (
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
        b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0"
        b"\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82"
    )


def test_sync_keyless_extract_register_and_mcp_stdio(tmp_path: Path):
    chart_file = tmp_path / "plot.png"
    chart_file.write_bytes(_tiny_png_bytes())

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/auth/register":
            return httpx.Response(
                201,
                json={
                    "api_key": "dc_live_testkey1234567890",
                    "key_prefix": "dc_live_testkey1",
                    "tier": "free",
                    "monthly_limit": 1000,
                    "unit_price_usd": 0.003,
                    "zero_charge_on_failure": True,
                    "auth_header": "Authorization: Bearer dc_live_testkey1234567890",
                    "docs_url": "https://cvil.ai/deepchart",
                    "auth_md_url": "https://cvil.ai/auth.md",
                },
            )
        if request.url.path == "/v1/usage":
            return httpx.Response(
                200,
                json={
                    "auth_mode": "api_key",
                    "tier": "free",
                    "used": 1,
                    "limit": 1000,
                    "remaining": 999,
                    "period": "month",
                    "unit_price_usd": 0.003,
                    "zero_charge_on_failure": True,
                    "upgrade_url": "https://cvil.ai/pricing",
                    "auth_md_url": "https://cvil.ai/auth.md",
                },
            )
        has_auth = "authorization" in request.headers
        return httpx.Response(
            200,
            json=_sample_ok_payload(
                auth_mode="api_key" if has_auth else "keyless",
                billed=1 if has_auth else 0,
                remaining=999 if has_auth else 19,
            ),
        )

    transport = httpx.MockTransport(handler)
    with DeepChart(base_url="https://api.cvil.ai", transport=transport) as client:
        res = client.extract(chart_file, include_audit=True)
        assert res.status == "ok"
        assert res.meta.auth_mode == "keyless"
        assert res.meta.billed_images == 0
        assert res.to_records() == [{"Year": 2024.0, "Series A": 10.0}, {"Year": 2025.0, "Series A": 15.0}]
        saved = res.save_csv(tmp_path / "out.csv")
        assert saved.read_text().startswith("Year,Series A\n")

        reg = client.register(email="dev@cvil.ai", label="ci")
        assert reg.api_key == "dc_live_testkey1234567890"
        assert client.api_key == reg.api_key

        res_auth = client.extract(chart_file)
        assert res_auth.meta.auth_mode == "api_key"
        assert res_auth.meta.billed_images == 1
        assert client.usage().remaining == 999

        mcp_res = handle_message(
            {
                "jsonrpc": "2.0",
                "id": 7,
                "method": "tools/call",
                "params": {"name": "extract_chart_to_csv", "arguments": {"image_path": str(chart_file)}},
            },
            client,
        )
        assert mcp_res is not None
        assert mcp_res["result"]["isError"] is False
        assert "Year,Series A\n" in mcp_res["result"]["content"][0]["text"]


def test_rate_limit_and_no_chart_errors():
    def handler(request: httpx.Request) -> httpx.Response:
        if "rate-limit" in str(request.content):
            return httpx.Response(
                429,
                headers={"Retry-After": "90"},
                json={
                    "error": {
                        "code": "keyless_daily_limit_exceeded",
                        "message": "Daily keyless limit reached",
                        "billed_images": 0,
                        "retry_after_seconds": 90,
                        "signup_url": "https://api.cvil.ai/v1/auth/register",
                        "auth_md_url": "https://cvil.ai/auth.md",
                    }
                },
            )
        payload = _sample_ok_payload()
        payload["status"] = "no_chart_detected"
        payload["series"] = []
        payload["meta"]["billed_images"] = 0
        return httpx.Response(200, json=payload)

    with DeepChart(base_url="https://api.cvil.ai", transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(RateLimitError) as rl:
            client.extract("https://example.com/rate-limit.png")
        assert rl.value.retry_after_seconds == 90
        assert rl.value.billed_images == 0
        assert rl.value.auth_md_url == "https://cvil.ai/auth.md"

        with pytest.raises(ChartNotFoundError) as nf:
            client.extract(_tiny_png_bytes(), raise_on_no_chart=True)
        assert nf.value.billed_images == 0


def test_async_extract_many():
    async def _run():
        transport = httpx.MockTransport(lambda req: httpx.Response(200, json=_sample_ok_payload()))
        async with AsyncDeepChart(base_url="https://api.cvil.ai", transport=transport) as client:
            res = await client.extract_many([_tiny_png_bytes(), _tiny_png_bytes()], concurrency=2)
            assert len(res) == 2
            assert all(r.status == "ok" for r in res)

    asyncio.run(_run())
