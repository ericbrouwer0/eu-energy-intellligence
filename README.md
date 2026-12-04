# GridLens

**European energy intelligence for people and agents.**

Compare electricity markets, understand generation, and find cheaper operating windows for a flexible industrial workload. A Python data pipeline and a read-only MCP interface sit behind the same dashboard.

![GridLens running with deterministic synthetic data](docs/dashboard.png)

## Run the demo

```bash
git clone https://github.com/ericbrouwer0/eu-energy-intellligence.git
cd eu-energy-intellligence
docker compose up --build -d
```

Open **http://localhost:8000**. First launch seeds five markets with 90 days of deterministic synthetic observations, covering **2 September to 30 November 2026**. No API credentials, LLM, or paid service is required. The demo never presents these observations as real market data.

Local development with Python 3.12 and [uv](https://docs.astral.sh/uv/):

```bash
uv sync --frozen
uv run gridlens serve
```

`serve` seeds an empty synthetic data directory automatically. `uv run gridlens seed` explicitly regenerates the same observations. Existing live data cannot be overwritten with synthetic data.

| Endpoint | Purpose |
| --- | --- |
| `/` | Dashboard, tool explorer, connection instructions |
| `/mcp/` | Authenticated Streamable HTTP MCP |
| `/health` | Process liveness |
| `/ready` | Published snapshot can be queried |
| `/api/query` | Validated analytical POST request |
| `/api/windows` | Contiguous operating windows |
| `/api/correlation` | Aligned hourly correlation |
| `/api/datasets`, `/api/freshness` | Discovery and provenance |

`/mcp` redirects to `/mcp/`. HTTP MCP access is disabled until `GRIDLENS_TOKEN` is configured. The public synthetic dashboard remains usable without a token.

## A two-minute demonstration

1. Switch Germany to the Netherlands. Prices, generation, correlation and operating windows update together.
2. Select 30D to compare the same period across all five markets.
3. Set a 500 kW workload for four hours. Compare complete operating windows with the mean cost of all eligible windows.
4. Open **Tool explorer** and run a predefined query. The structured response includes units, coverage and synthetic-data status.
5. Connect an MCP client and ask it to compare markets or explain a scheduling result.

The project demonstrates ingestion, analytical correctness, a constrained agent interface and a usable product in one deployable application. The agent chooses tools; deterministic code performs the calculations.

## Architecture

```mermaid
flowchart LR
    EC[Energy-Charts API] --> V[Validate and normalize]
    SEED[Deterministic seed] --> W[Single writer]
    V --> W
    W --> DB[(DuckDB: raw / core / analytics)]
    DB --> P[Atomic snapshot publication]
    P --> RO[Read-only analytics service]
    RO --> MCP[Official MCP SDK]
    RO --> REST[FastAPI]
    REST --> UI[Plotly dashboard]
    MCP --> AGENT[External AI clients]
```

Python 3.12, uv, DuckDB, HTTPX, Pydantic, the official MCP Python SDK, FastAPI, Plotly.js, Pytest, Ruff, Docker Compose and GitHub Actions. Dependencies are resolved in `uv.lock`. Plotly.js is served locally from the pinned Python package. Fonts have a system fallback.

## MCP connection

### Local stdio

Run `uv run gridlens seed`, then configure a client with:

```json
{
  "mcpServers": {
    "gridlens": {
      "command": "uv",
      "args": ["--directory", "/absolute/path/to/eu-energy-intellligence", "run", "gridlens", "mcp", "--transport", "stdio"]
    }
  }
}
```

This configuration shape is illustrative for clients using `mcpServers`. The official Python client is tested end to end; specific desktop clients have not been independently certified.

### Streamable HTTP

Set a strong random `GRIDLENS_TOKEN` in your environment or `.env`, restart the server, and connect to `http://localhost:8000/mcp/`. The official client supports a configured HTTPX client:

```python
import asyncio
import os
import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


async def main():
    async with httpx.AsyncClient(
        headers={"Authorization": f"Bearer {os.environ['GRIDLENS_TOKEN']}"}
    ) as http:
        async with streamable_http_client("http://localhost:8000/mcp/", http_client=http) as (
            read,
            write,
            _,
        ):
            async with ClientSession(read, write) as client:
                await client.initialize()
                print(await client.list_tools())
                print(await client.call_tool("list_datasets", {}))


asyncio.run(main())
```

**Static bearer authentication is not MCP OAuth.** Clients that require OAuth discovery need an OAuth implementation before they can use the remote server. Remote deployments require TLS. Tokens are never placed in the dashboard HTML or logs. Live REST endpoints also require authentication; enter the deployment token under **Connect an agent** to use the live dashboard. The page retains it in memory only.

| Tool | Purpose |
| --- | --- |
| `list_datasets` | Discover markets, units, licensing and date coverage |
| `describe_dataset` | Inspect schemas and metric definitions |
| `get_data_freshness` | Check published data and ingestion status |
| `query_energy_data` | Query bounded prices, generation or load |
| `compare_markets` | Compare period aggregates |
| `analyse_price_generation_correlation` | Pearson correlation of complete UTC hours |
| `find_cheapest_energy_windows` | Rank complete historical operating windows |

Example prompts:

- Compare Dutch and German electricity prices for November 2026.
- Which available market has the highest renewable generation share in that period?
- How does wind generation correlate with German electricity prices?
- Where were negative prices most frequent?
- Find four consecutive hours for a 500 kW German factory workload.
- Produce an energy report with source, coverage and synthetic-data status.

For live data, ask the agent to discover available dates first.

## Live ingestion

[Energy-Charts API documentation](https://api.energy-charts.info/) and its OpenAPI specification were inspected on 4 December 2026. GridLens uses `/v2/price` and `/v2/public_power`, which provide timezone-aware timestamps, interval lengths, units and licenses. See [source verification](docs/data-and-methods.md).

Use a separate directory:

```bash
export GRIDLENS_DATA_MODE=live
export GRIDLENS_DATA_DIR=data/live
export GRIDLENS_MARKETS='["DE-LU","NL"]'
export GRIDLENS_COUNTRIES='["de","nl"]'
uv run gridlens backfill --start 2025-01-01 --end 2025-01-07
uv run gridlens status
uv run gridlens sync
```

Price bidding zones and generation countries are configured independently. The reviewed allowlists are DE-LU, NL, FR, BE, AT and de, nl, fr, be, at. The default backfill is 90 days; explicit ranges support up to ten years, subject to source availability. A two-year backfill is supported but intentionally slow under public API rate limits. Start with one day before a large backfill.

The pipeline requests one local calendar day at a time, no more than one request every 31 seconds per endpoint. HTTP 429 honors `Retry-After`, including HTTP-date headers. Other transient failures use bounded retries with jitter. Missing, truncated, unlicensed, overlapping, non-finite or unmapped observations fail publication. Negative prices remain valid. Missing generation is never turned into zero. Load is ingested when supplied.

`sync` re-fetches the previous seven complete days. Daily replacements are idempotent and reflect source corrections. A failed run leaves the previous snapshot and watermarks unchanged; sanitized failure events are retained in `failures.jsonl`. No automatic synthetic fallback exists.

Optional scheduling:

```bash
GRIDLENS_SYNC_FREQUENCY_SECONDS=21600 uv run gridlens schedule
```

Run this as a separate supervised process in live mode, sharing the same data directory. Each iteration finishes before the next delay begins. A filesystem writer lock prevents overlap with manual runs.

## Data and calculation contracts

The three schemas are `raw`, `core` and `analytics`. A common `core.observations` fact table stores dataset, market, UTC timestamp, interval minutes, original category, normalized category, value and lineage. Domain views expose `core.electricity_prices`, `core.electricity_generation` and `core.electricity_load`. Run records, watermarks and per-dataset market metadata are separate tables.

Curated views cover hourly/daily prices, hourly/daily generation energy, generation mix, renewable share, market comparisons, negative-price hours, weighted volatility and coverage. The service additionally applies request-specific bounds and coverage calculations.

- Prices and power use duration-weighted means. MW × hours gives MWh.
- Source intervals of 15, 30 and 60 minutes must align with hour boundaries.
- Wind onshore/offshore and other categories are summed before averaging.
- Renewables include wind, solar, natural hydro, biomass and geothermal. The denominator is mapped public generation, including storage output. Imports, consumption and upstream aggregate shares are excluded. This is not a share of electricity consumption.
- UTC calendar boundaries define query dates. Window responses additionally show market-local timestamps with explicit offsets. DST evaluation covers both the 23-hour and 25-hour local day.
- Correlation uses complete, aligned UTC hours. Constant series and fewer than three pairs produce a null coefficient. Correlation is not evidence of causation.
- Window candidates begin at source interval boundaries, may end partway through the final interval, and never bridge missing data. Operating restrictions use market-local hours. Results exclude fees, taxes, contracts and operational feasibility.

## Security and operations

No SQL endpoint is exposed. Pydantic schemas reject unknown fields and constrain datasets, markets, categories, ordering, date ranges and row counts. SQL identifiers come only from allowlists; values are bound parameters.

Readers open immutable snapshots in read-only mode. External filesystem/network access and automatic extension installation/loading are disabled. DuckDB configuration is locked, with only the session timezone exempted so parallel readers can explicitly use UTC. Queries use at most two DuckDB threads, a 256 MB memory limit and four concurrent slots per process. A timer calls DuckDB's actual `interrupt()` method after the configured query timeout. Python window searches have separately bounded ranges and durations. Structured audit logs contain query timing, not credentials or source payloads.

A single writer builds a staging database and checkpoints it before atomic manifest replacement on the same filesystem. Readers pin one snapshot per service operation. Snapshots are retained rather than deleted under active readers. **Cleanup is offline:** stop all readers and writers, keep the file named in `manifest.json`, and remove older `snapshot-*.duckdb` files. This trades disk usage for a simple, safe single-host deployment.

Docker runs as UID 10001, with a read-only root filesystem, a writable data volume, dropped capabilities and localhost port binding. See [VPS deployment](docs/deployment.md).

## Verification

```bash
uv run pytest -q
uv run ruff check .
uv run ruff format --check .
uv run python evaluations/run.py
```

Verified on 4 December 2026: **57 tests passed**, including **26 numerical evaluation cases**. Ruff checks passed. Docker Compose built and started successfully with a healthy readiness check. Desktop and 390px mobile browser checks covered filters, navigation and tool execution without JavaScript errors. One upstream Starlette/httpx test-client deprecation warning remains.

The numerical runner writes [per-case results](evaluations/results.json) with pass/fail, measured case latency and assertion explanations. It covers weighted means, negative prices, missing values, market comparisons, generation energy/share, correlation, mixed intervals, contiguous windows and DST. These are deterministic analytical evaluations, not LLM task accuracy or production benchmarks.

The automated suite also checks API parsing, retry behavior, idempotency, watermark publication, failed-snapshot preservation, authentication, hostile inputs, resource limits, concurrent UTC queries, and real official MCP client discovery/invocation over stdio and Streamable HTTP. CI uses mocked upstream responses and does not call live energy APIs.

Optional live verification: `uv run python docs/live-smoke.py`. Browser screenshots in `docs/` come from the actual application.

## Deliberate limits and next steps

- This is a single-host portfolio application, not a trading or forecasting system.
- SDK 1.30 is pinned through the stable 1.x line. SDK v2 migration is a separate upgrade; the implementation follows the installed official SDK rather than mixing incompatible examples.
- The query interface exposes a fixed set of meaningful metrics and groupings rather than an arbitrary SQL-like expression language.
- Only UTC day/hour aggregation is exposed. Market-local times are available for operating windows; arbitrary local-day grouping is future work.
- A backfill publishes as a whole. A failed long job must be retried; use smaller date ranges for operational checkpoints.
- Snapshots retain raw provenance alongside curated data, but tools cannot query the raw schema. Offline snapshot cleanup is manual.
- General analytical queries allow 366 days and 5,000 returned rows. The dashboard allows 90 days; window searches allow 32 days. Long correlation requests that exceed the row cap are rejected.
- Public API availability and licenses can change. License checks fail closed. There is no promise that every historical day is complete.
- OAuth, hosted public deployment, weather enrichment and external-agent task evaluation are not included.

Code is MIT licensed. Synthetic observations are CC0. Real source data retains its dataset-specific license and attribution.
