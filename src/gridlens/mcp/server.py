from datetime import date
from typing import Any, Literal

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings

from gridlens.analytics.queries import Analytics, Query, WindowQuery
from gridlens.config import Settings
from gridlens.storage.snapshots import manifest


def create_mcp(settings=None):
    settings = settings or Settings()
    service = Analytics(settings)
    server = FastMCP(
        "GridLens",
        stateless_http=True,
        json_response=True,
        streamable_http_path="/",
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=[h + ":*" for h in settings.allowed_hosts] + settings.allowed_hosts,
            allowed_origins=settings.allowed_origins,
        ),
    )

    @server.tool()
    def list_datasets() -> dict[str, Any]:
        """Discover energy datasets, markets, UTC coverage, source and dataset licensing."""
        return service.datasets()

    @server.tool()
    def describe_dataset(dataset: Literal["prices", "generation", "load"]) -> dict[str, Any]:
        """Inspect dimensions and metric definitions before querying."""
        return {
            "dataset": dataset,
            "query_schema": Query.model_json_schema(),
            "definitions": {
                "value": "Duration-weighted mean price or power",
                "energy_mwh": "Power in MW multiplied by interval hours; never applied to prices",
                "renewables": "Wind, solar, hydro excluding pumped storage, biomass and geothermal",
                "denominator": "All mapped public generation, including pumped output; excludes imports, load and storage consumption",
                "coverage": "Valid duration divided by expected duration, per category",
            },
            "time": "UTC date boundaries. Window results also include market-local time.",
            "example": {
                "dataset": dataset,
                "markets": ["DE-LU" if dataset == "prices" else "de"],
                "start": "2026-11-24",
                "end": "2026-11-30",
                "granularity": "day",
            },
            **service.provenance(manifest(settings)),
        }

    @server.tool()
    def get_data_freshness() -> dict[str, Any]:
        """Read published ingestion status and per-market observation coverage."""
        return service.freshness()

    @server.tool()
    def query_energy_data(query: Query) -> dict[str, Any]:
        """Query weighted prices or generation through bounded, allowlisted dimensions. Dates inclusive UTC."""
        return service.query(query)

    @server.tool()
    def compare_markets(query: Query) -> dict[str, Any]:
        """Compare weighted market metrics. Use prices with bidding zones; generation with country codes."""
        return service.query(query.model_copy(update={"granularity": "total"}))

    @server.tool()
    def analyse_price_generation_correlation(
        bidding_zone: str,
        start: date,
        end: date,
        category: Literal["wind", "solar", "hydro", "gas", "nuclear"] = "wind",
    ) -> dict[str, Any]:
        """Pearson correlation of complete aligned hourly prices and generation. Does not establish causation."""
        Query(markets=[bidding_zone], start=start, end=end)
        return service.correlation(bidding_zone, start, end, category)

    @server.tool()
    def find_cheapest_energy_windows(query: WindowQuery) -> dict[str, Any]:
        """Find complete contiguous historical operating windows and wholesale cost for a flexible workload."""
        return service.windows(query)

    return server
