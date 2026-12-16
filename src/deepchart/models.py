"""Pydantic v2 response models for DeepChart by CVIL."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field


class AxisMeta(BaseModel):
    label: str | None = None
    scale: str = "linear"
    unit: str | None = None
    calibrated: bool = True
    range: list[float] | None = None


class DataPoint(BaseModel):
    x: float | str
    y: float


class ExtractedSeries(BaseModel):
    name: str
    source: str = "native_stroke"
    color: str | None = None
    line_style: str | None = None
    point_count: int = 0
    points: list[DataPoint] = Field(default_factory=list)


class TableData(BaseModel):
    columns: list[str]
    rows: list[list[float | str | None]] = Field(default_factory=list)


class AuditInfo(BaseModel):
    ours_ok: bool
    gemini_ok: bool
    native_stroke_ratio: float
    series_sources: dict[str, str] = Field(default_factory=dict)
    axis_calibration: dict[str, Any] | None = None
    warnings: list[str] = Field(default_factory=list)


class ExtractionMeta(BaseModel):
    model_version: str
    engine_commit: str
    latency_ms: int
    billed_images: int
    unit_price_usd: float
    auth_mode: str
    tier: str
    remaining_quota: int | None = None
    cached: bool = False
    image_sha256: str
    image_width: int
    image_height: int


class ExtractResult(BaseModel):
    id: str
    status: Literal["ok", "no_chart_detected", "extraction_error"]
    chart_type: str = "2d_line_plot"
    title: str | None = None
    axes: dict[str, AxisMeta] = Field(default_factory=dict)
    series: list[ExtractedSeries] = Field(default_factory=list)
    table: TableData | None = None
    csv: str | None = None
    markdown: str | None = None
    audit: AuditInfo | None = None
    error: dict[str, Any] | None = None
    meta: ExtractionMeta

    def to_records(self) -> list[dict[str, float | str | None]]:
        """Return rows as a list of dicts without requiring pandas."""
        if not self.table:
            return []
        cols = self.table.columns
        return [dict(zip(cols, row)) for row in self.table.rows]

    def to_dataframe(self):
        """Convert extracted table to a pandas DataFrame (requires `pip install deepchart[pandas]`)."""
        try:
            import pandas as pd
        except ImportError as exc:
            raise ImportError(
                "pandas is required for to_dataframe(). Install with: pip install 'deepchart[pandas]'"
            ) from exc
        if not self.table:
            return pd.DataFrame()
        return pd.DataFrame(self.table.rows, columns=self.table.columns)

    def save_csv(self, path: str | Path) -> Path:
        """Write extracted CSV string to disk."""
        target = Path(path)
        target.write_text(self.csv or "", encoding="utf-8")
        return target


class UsageInfo(BaseModel):
    auth_mode: str
    tier: str
    used: int
    limit: int
    remaining: int
    period: Literal["day", "month"]
    unit_price_usd: float
    zero_charge_on_failure: bool = True
    upgrade_url: str
    auth_md_url: str


class RegistrationResult(BaseModel):
    api_key: str
    key_prefix: str
    tier: str
    monthly_limit: int
    unit_price_usd: float
    zero_charge_on_failure: bool = True
    auth_header: str
    docs_url: str
    auth_md_url: str


class PdfChartItem(BaseModel):
    page: int
    chart_index: int
    status: Literal["ok", "no_chart_detected", "extraction_error"]
    chart_type: str = "2d_line_plot"
    figure_title: str | None = None
    panel_title: str | None = None
    box_2d: list[float] | None = None
    y_unit: str | None = None
    x_cadence: str | None = None
    axes: dict[str, AxisMeta] = Field(default_factory=dict)
    series: list[ExtractedSeries] = Field(default_factory=list)
    table: TableData | None = None
    csv: str | None = None
    markdown: str | None = None
    html_table: str | None = None
    audit: AuditInfo | None = None
    error: dict[str, Any] | None = None

    def to_records(self) -> list[dict[str, float | str | None]]:
        if not self.table:
            return []
        cols = self.table.columns
        return [dict(zip(cols, row)) for row in self.table.rows]

    def to_dataframe(self):
        try:
            import pandas as pd
        except ImportError as exc:
            raise ImportError(
                "pandas is required for to_dataframe(). Install with: pip install 'deepchart[pandas]'"
            ) from exc
        if not self.table:
            return pd.DataFrame()
        return pd.DataFrame(self.table.rows, columns=self.table.columns)


class PdfExtractionMeta(BaseModel):
    model_version: str
    engine_commit: str
    router_model: str = "gemini-2.5-flash"
    router_thinking_budget: int = 0
    latency_ms: int
    total_pages: int
    pages_processed: list[int] = Field(default_factory=list)
    charts_detected: int
    charts_extracted: int
    billed_images: int
    unit_price_usd: float
    auth_mode: str
    tier: str
    remaining_quota: int | None = None
    cached: bool = False
    pdf_sha256: str


class ExtractPdfResult(BaseModel):
    id: str
    status: Literal["ok", "no_charts_detected", "extraction_error"]
    charts: list[PdfChartItem] = Field(default_factory=list)
    markdown: str | None = None
    error: dict[str, Any] | None = None
    meta: PdfExtractionMeta
