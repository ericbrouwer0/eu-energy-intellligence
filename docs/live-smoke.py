"""Opt-in single-day upstream smoke. Prints schema metadata, never persists raw data."""

from gridlens.config import MARKETS, Settings
from gridlens.ingestion.client import EnergyClient
from gridlens.ingestion.schemas import parse

if __name__ == "__main__":
    settings = Settings()
    client = EnergyClient(settings.api_base_url)
    try:
        for zone, meta in MARKETS.items():
            for endpoint, key, market in [
                ("price", "bzn", zone),
                ("public_power", "country", meta["country"]),
            ]:
                rows, envelope = parse(
                    client.fetch(
                        endpoint, {key: market, "start": "2025-01-01", "end": "2025-01-01"}
                    ),
                    zone,
                    meta["country"],
                    "smoke",
                )
                print(
                    zone,
                    endpoint,
                    len(rows),
                    envelope.interval_minutes,
                    envelope.license,
                    flush=True,
                )
    finally:
        client.client.close()
