# DeepChart Python SDK (`deepchart`)

Official Python SDK, 1-command CLI, and local stdio MCP wrapper for **DeepChart by CVIL** (`cvil.ai`) — turn static chart images (`PNG`, `JPEG`, `WebP`) into calibrated numeric `(x, y)` series, DataFrames, CSV, and Markdown tables in ~2.5s at **$0.003 per image**.

- **Accuracy:** 96.40% ChartInfo mean (99.28% median) on 190 scientific charts (#1/38) · 95.12% on Official-2000 · **#2 overall on ParseBench 2 pure-line charts**
- **Keyless before signup:** works out of the box with **20 chart images/day** per IP (no API key required)
- **Free developer tier:** **1,000 images/month** (no credit card) via `DeepChart().register()`
- **Zero-charge guarantee:** failed extractions or non-chart images return `billed_images=0` and are never billed

## Install

```bash
pip install deepchart
# Optional pandas DataFrame support:
pip install "deepchart[pandas]"
```

## 3-Line Quickstart (No API Key Required)

```python
from deepchart import DeepChart

client = DeepChart()  # keyless by default, or pass api_key="dc_live_..." / DEEPCHART_API_KEY
res = client.extract("figure1.png")  # accepts Path, str, URL, bytes, file-like, or PIL.Image
print(res.csv)
# df = res.to_dataframe()
```

### Async & Batch Extraction

```python
import asyncio
from deepchart import AsyncDeepChart

async def main():
    async with AsyncDeepChart() as client:
        results = await client.extract_many(["fig1.png", "fig2.png", "fig3.png"], concurrency=4)
        for r in results:
            print(r.title, len(r.series), r.meta.latency_ms)

asyncio.run(main())
```

### 1-Command CLI

```bash
deepchart extract figure1.png --format csv
deepchart extract https://example.com/chart.png --format markdown --audit
deepchart usage
deepchart register --email you@company.com
```

### Hosted & Local MCP

```bash
# Hosted remote MCP (Official Registry: ai.cvil/deepchart)
claude mcp add --transport http deepchart https://mcp.cvil.ai/mcp

# Local stdio MCP (reads local disk PNGs directly)
uvx --from deepchart deepchart-mcp
```

## Pricing

| Tier | Quota / Price | Credit Card |
|---|---|---|
| **Keyless** | 20 chart images / day per IP | No |
| **Free Developer** | 1,000 chart images / month | No |
| **Pay-As-You-Go** | **$0.003 / chart image** ($3.00 / 1,000) | Only above free tier |

Links: [cvil.ai/deepchart](https://cvil.ai/deepchart) · [auth.md](https://cvil.ai/auth.md) · [llms.txt](https://cvil.ai/llms.txt) · [pricing.json](https://cvil.ai/pricing.json)
