"""Synchronous and asynchronous clients for the DeepChart API (keyless by default)."""
from __future__ import annotations

import asyncio
import io
import os
from pathlib import Path
import time
from typing import Any, BinaryIO, Sequence

import httpx

from deepchart.errors import (
    AuthenticationError,
    ChartNotFoundError,
    DeepChartError,
    InputError,
    RateLimitError,
)
from deepchart.models import ExtractPdfResult, ExtractResult, RegistrationResult, UsageInfo

DEFAULT_BASE_URL = "https://api.cvil.ai"
DEFAULT_TIMEOUT = 120.0
RETRYABLE_STATUSES = {502, 503, 504}


def _prepare_pdf_source(source: str | Path | bytes | bytearray | BinaryIO) -> tuple[str, Any]:
    if isinstance(source, Path):
        return "bytes", (source.name, source.read_bytes(), "application/pdf")
    if isinstance(source, str):
        if _is_http_url(source):
            return "url", source.strip()
        p = Path(source)
        if p.is_file():
            return "bytes", (p.name, p.read_bytes(), "application/pdf")
        raise InputError(f"PDF file not found and not an HTTP(S) URL: {source}", code="file_not_found")
    if isinstance(source, (bytes, bytearray)):
        return "bytes", ("document.pdf", bytes(source), "application/pdf")
    if hasattr(source, "read") and callable(source.read):
        data = source.read()
        if not isinstance(data, (bytes, bytearray)):
            raise InputError("File-like object must yield bytes.", code="invalid_input")
        name = getattr(source, "name", "document.pdf")
        fname = Path(str(name)).name if name else "document.pdf"
        return "bytes", (fname, bytes(data), "application/pdf")
    raise InputError("Unsupported PDF input type. Pass a file path, URL, bytes, or file-like object.", code="invalid_input")


def _is_http_url(value: str) -> bool:
    lower = value.strip().lower()
    return lower.startswith("http://") or lower.startswith("https://")


def _prepare_source(
    source: str | Path | bytes | bytearray | BinaryIO | Any,
) -> tuple[str, Any]:
    """Classify input into ('url', str) or ('bytes', (filename, bytes, content_type))."""
    if isinstance(source, Path):
        data = source.read_bytes()
        return "bytes", (source.name, data, _guess_mime(source.name, data))
    if isinstance(source, str):
        if _is_http_url(source):
            return "url", source.strip()
        p = Path(source)
        if p.is_file():
            data = p.read_bytes()
            return "bytes", (p.name, data, _guess_mime(p.name, data))
        raise InputError(f"File not found and not an HTTP(S) URL: {source}", code="file_not_found")
    if isinstance(source, (bytes, bytearray)):
        data = bytes(source)
        return "bytes", ("chart.png", data, _guess_mime("chart.png", data))
    if hasattr(source, "read") and callable(source.read):
        data = source.read()
        if not isinstance(data, (bytes, bytearray)):
            raise InputError("File-like object must yield bytes.", code="invalid_input")
        name = getattr(source, "name", "chart.png")
        fname = Path(str(name)).name if name else "chart.png"
        return "bytes", (fname, bytes(data), _guess_mime(fname, bytes(data)))
    # PIL.Image duck-typing without hard Pillow dependency
    if hasattr(source, "save") and callable(source.save) and hasattr(source, "size"):
        buf = io.BytesIO()
        source.save(buf, format="PNG")
        return "bytes", ("chart.png", buf.getvalue(), "image/png")
    raise InputError(
        "Unsupported chart input type. Pass a file path, URL, bytes, file-like object, or PIL.Image.",
        code="invalid_input",
    )


def _guess_mime(filename: str, data: bytes) -> str:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    lower = filename.lower()
    if lower.endswith((".jpg", ".jpeg")):
        return "image/jpeg"
    if lower.endswith(".webp"):
        return "image/webp"
    return "image/png"


def _raise_for_response(resp: httpx.Response) -> None:
    if resp.status_code < 400:
        return
    err: dict[str, Any] = {}
    try:
        body = resp.json()
        if isinstance(body, dict) and isinstance(body.get("error"), dict):
            err = body["error"]
    except Exception:
        pass
    msg = str(err.get("message") or resp.text or f"HTTP {resp.status_code}")
    code = str(err.get("code") or f"http_{resp.status_code}")

    if resp.status_code == 401:
        raise AuthenticationError(msg, code=code, status_code=401)
    if resp.status_code == 429:
        retry_after = err.get("retry_after_seconds")
        if retry_after is None and resp.headers.get("retry-after"):
            try:
                retry_after = int(resp.headers["retry-after"])
            except ValueError:
                retry_after = None
        raise RateLimitError(
            msg,
            code=code,
            retry_after_seconds=retry_after,
            signup_url=err.get("signup_url"),
            auth_md_url=err.get("auth_md_url"),
        )
    if resp.status_code in (400, 413, 415, 422):
        raise InputError(msg, code=code, status_code=resp.status_code)
    raise DeepChartError(msg, code=code, status_code=resp.status_code)


class DeepChart:
    """Synchronous client for DeepChart by CVIL. Works without an API key (20 charts/day)."""

    def __init__(
        self,
        api_key: str | None = None,
        *,
        base_url: str | None = None,
        timeout: float = DEFAULT_TIMEOUT,
        max_retries: int = 2,
        transport: httpx.BaseTransport | None = None,
    ):
        self.api_key = api_key if api_key is not None else os.environ.get("DEEPCHART_API_KEY")
        self.base_url = (base_url or os.environ.get("DEEPCHART_BASE_URL") or DEFAULT_BASE_URL).rstrip("/")
        self.max_retries = max(0, max_retries)
        self._client = httpx.Client(
            base_url=self.base_url,
            timeout=timeout,
            transport=transport,
            headers={"User-Agent": "deepchart-python/0.2.1"},
        )

    def _headers(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        h = dict(extra or {})
        if self.api_key:
            h["Authorization"] = f"Bearer {self.api_key}"
        return h

    def _request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        last_exc: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                resp = self._client.request(method, path, **kwargs)
                if resp.status_code in RETRYABLE_STATUSES and attempt < self.max_retries:
                    time.sleep(0.4 * (2**attempt))
                    continue
                _raise_for_response(resp)
                return resp
            except (httpx.ConnectError, httpx.ReadTimeout) as exc:
                last_exc = exc
                if attempt < self.max_retries:
                    time.sleep(0.4 * (2**attempt))
                    continue
                raise DeepChartError(f"Network error contacting DeepChart API: {exc}", code="network_error") from exc
        raise DeepChartError(f"Request failed: {last_exc}", code="network_error")

    def extract(
        self,
        source: str | Path | bytes | bytearray | BinaryIO | Any,
        *,
        formats: Sequence[str] | None = None,
        include_audit: bool = False,
        raise_on_no_chart: bool = False,
    ) -> ExtractResult:
        """Extract numeric series, table, CSV, and Markdown from a chart image."""
        kind, payload = _prepare_source(source)
        req_formats = list(formats) if formats is not None else ["json", "table", "csv", "markdown"]
        if kind == "url":
            resp = self._request(
                "POST",
                "/v1/extract",
                headers=self._headers(),
                json={
                    "image_url": payload,
                    "formats": req_formats,
                    "include_audit": include_audit,
                },
            )
        else:
            fname, data, mime = payload
            resp = self._request(
                "POST",
                "/v1/extract",
                headers=self._headers(),
                files={"file": (fname, data, mime)},
                data={
                    "formats": ",".join(req_formats),
                    "include_audit": "true" if include_audit else "false",
                },
            )
        result = ExtractResult.model_validate(resp.json())
        if raise_on_no_chart and result.status == "no_chart_detected":
            raise ChartNotFoundError()
        return result

    def chart_to_csv(self, source: str | Path | bytes | bytearray | BinaryIO | Any) -> str:
        """Convenience wrapper returning clean RFC-4180 CSV directly."""
        res = self.extract(source, formats=["csv", "table"], raise_on_no_chart=True)
        return res.csv or ""

    def extract_pdf(
        self,
        source: str | Path | bytes | bytearray | BinaryIO,
        *,
        pages: str | None = None,
        formats: Sequence[str] | None = None,
        include_audit: bool = False,
        include_html: bool = False,
    ) -> ExtractPdfResult:
        """Detect and extract all chart panels across selected PDF pages (ParseBench-2 #2 pipeline)."""
        kind, payload = _prepare_pdf_source(source)
        req_formats = list(formats) if formats is not None else ["json", "table", "csv", "markdown"]
        if kind == "url":
            body: dict[str, Any] = {
                "pdf_url": payload,
                "formats": req_formats,
                "include_audit": include_audit,
                "include_html": include_html,
            }
            if pages:
                body["pages"] = pages
            resp = self._request("POST", "/v1/extract/pdf", headers=self._headers(), json=body)
        else:
            fname, data, mime = payload
            form_data: dict[str, str] = {
                "formats": ",".join(req_formats),
                "include_audit": "true" if include_audit else "false",
                "include_html": "true" if include_html else "false",
            }
            if pages:
                form_data["pages"] = pages
            resp = self._request(
                "POST",
                "/v1/extract/pdf",
                headers=self._headers(),
                files={"file": (fname, data, mime)},
                data=form_data,
            )
        return ExtractPdfResult.model_validate(resp.json())

    def usage(self) -> UsageInfo:
        """Inspect remaining keyless or API-key quota."""
        resp = self._request("GET", "/v1/usage", headers=self._headers())
        return UsageInfo.model_validate(resp.json())

    def register(
        self,
        *,
        email: str | None = None,
        label: str | None = None,
        agent_name: str | None = None,
        apply: bool = True,
    ) -> RegistrationResult:
        """Programmatically obtain a free API key (100 charts/month, valid email required, no credit card)."""
        body = {k: v for k, v in {"email": email, "label": label, "agent_name": agent_name}.items() if v is not None}
        resp = self._request("POST", "/v1/auth/register", json=body)
        reg = RegistrationResult.model_validate(resp.json())
        if apply:
            self.api_key = reg.api_key
        return reg

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "DeepChart":
        return self

    def __exit__(self, *args: Any) -> None:
        self.close()


class AsyncDeepChart:
    """Asynchronous client for DeepChart by CVIL with bounded batch concurrency."""

    def __init__(
        self,
        api_key: str | None = None,
        *,
        base_url: str | None = None,
        timeout: float = DEFAULT_TIMEOUT,
        max_retries: int = 2,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.api_key = api_key if api_key is not None else os.environ.get("DEEPCHART_API_KEY")
        self.base_url = (base_url or os.environ.get("DEEPCHART_BASE_URL") or DEFAULT_BASE_URL).rstrip("/")
        self.max_retries = max(0, max_retries)
        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            timeout=timeout,
            transport=transport,
            headers={"User-Agent": "deepchart-python/0.2.1"},
        )

    def _headers(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        h = dict(extra or {})
        if self.api_key:
            h["Authorization"] = f"Bearer {self.api_key}"
        return h

    async def _request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        last_exc: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                resp = await self._client.request(method, path, **kwargs)
                if resp.status_code in RETRYABLE_STATUSES and attempt < self.max_retries:
                    await asyncio.sleep(0.4 * (2**attempt))
                    continue
                _raise_for_response(resp)
                return resp
            except (httpx.ConnectError, httpx.ReadTimeout) as exc:
                last_exc = exc
                if attempt < self.max_retries:
                    await asyncio.sleep(0.4 * (2**attempt))
                    continue
                raise DeepChartError(f"Network error contacting DeepChart API: {exc}", code="network_error") from exc
        raise DeepChartError(f"Request failed: {last_exc}", code="network_error")

    async def extract(
        self,
        source: str | Path | bytes | bytearray | BinaryIO | Any,
        *,
        formats: Sequence[str] | None = None,
        include_audit: bool = False,
        raise_on_no_chart: bool = False,
    ) -> ExtractResult:
        kind, payload = _prepare_source(source)
        req_formats = list(formats) if formats is not None else ["json", "table", "csv", "markdown"]
        if kind == "url":
            resp = await self._request(
                "POST",
                "/v1/extract",
                headers=self._headers(),
                json={
                    "image_url": payload,
                    "formats": req_formats,
                    "include_audit": include_audit,
                },
            )
        else:
            fname, data, mime = payload
            resp = await self._request(
                "POST",
                "/v1/extract",
                headers=self._headers(),
                files={"file": (fname, data, mime)},
                data={
                    "formats": ",".join(req_formats),
                    "include_audit": "true" if include_audit else "false",
                },
            )
        result = ExtractResult.model_validate(resp.json())
        if raise_on_no_chart and result.status == "no_chart_detected":
            raise ChartNotFoundError()
        return result

    async def extract_many(
        self,
        sources: Sequence[str | Path | bytes | bytearray | BinaryIO | Any],
        *,
        concurrency: int = 4,
        formats: Sequence[str] | None = None,
        include_audit: bool = False,
    ) -> list[ExtractResult]:
        """Concurrently extract multiple chart images with bounded in-flight requests."""
        sem = asyncio.Semaphore(max(1, concurrency))

        async def _one(src: Any) -> ExtractResult:
            async with sem:
                return await self.extract(src, formats=formats, include_audit=include_audit)

        return list(await asyncio.gather(*[_one(s) for s in sources]))

    async def extract_pdf(
        self,
        source: str | Path | bytes | bytearray | BinaryIO,
        *,
        pages: str | None = None,
        formats: Sequence[str] | None = None,
        include_audit: bool = False,
        include_html: bool = False,
    ) -> ExtractPdfResult:
        """Detect and extract all chart panels across selected PDF pages asynchronously."""
        kind, payload = _prepare_pdf_source(source)
        req_formats = list(formats) if formats is not None else ["json", "table", "csv", "markdown"]
        if kind == "url":
            body: dict[str, Any] = {
                "pdf_url": payload,
                "formats": req_formats,
                "include_audit": include_audit,
                "include_html": include_html,
            }
            if pages:
                body["pages"] = pages
            resp = await self._request("POST", "/v1/extract/pdf", headers=self._headers(), json=body)
        else:
            fname, data, mime = payload
            form_data: dict[str, str] = {
                "formats": ",".join(req_formats),
                "include_audit": "true" if include_audit else "false",
                "include_html": "true" if include_html else "false",
            }
            if pages:
                form_data["pages"] = pages
            resp = await self._request(
                "POST",
                "/v1/extract/pdf",
                headers=self._headers(),
                files={"file": (fname, data, mime)},
                data=form_data,
            )
        return ExtractPdfResult.model_validate(resp.json())

    async def usage(self) -> UsageInfo:
        resp = await self._request("GET", "/v1/usage", headers=self._headers())
        return UsageInfo.model_validate(resp.json())

    async def register(
        self,
        *,
        email: str | None = None,
        label: str | None = None,
        agent_name: str | None = None,
        apply: bool = True,
    ) -> RegistrationResult:
        body = {k: v for k, v in {"email": email, "label": label, "agent_name": agent_name}.items() if v is not None}
        resp = await self._request("POST", "/v1/auth/register", json=body)
        reg = RegistrationResult.model_validate(resp.json())
        if apply:
            self.api_key = reg.api_key
        return reg

    async def aclose(self) -> None:
        await self._client.aclose()

    async def __aenter__(self) -> "AsyncDeepChart":
        return self

    async def __aexit__(self, *args: Any) -> None:
        await self.aclose()
