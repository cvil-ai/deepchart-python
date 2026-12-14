"""Official Python SDK for DeepChart by CVIL (https://cvil.ai/deepchart)."""

from deepchart.client import AsyncDeepChart, DeepChart
from deepchart.errors import (
    AuthenticationError,
    ChartNotFoundError,
    DeepChartError,
    InputError,
    RateLimitError,
)
from deepchart.models import (
    AuditInfo,
    AxisMeta,
    DataPoint,
    ExtractedSeries,
    ExtractionMeta,
    ExtractResult,
    RegistrationResult,
    TableData,
    UsageInfo,
)

__version__ = "0.1.0"

__all__ = [
    "__version__",
    "DeepChart",
    "AsyncDeepChart",
    "ExtractResult",
    "ExtractedSeries",
    "DataPoint",
    "TableData",
    "AxisMeta",
    "AuditInfo",
    "ExtractionMeta",
    "UsageInfo",
    "RegistrationResult",
    "DeepChartError",
    "RateLimitError",
    "AuthenticationError",
    "InputError",
    "ChartNotFoundError",
]
