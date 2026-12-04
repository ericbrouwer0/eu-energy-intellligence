import copy
from datetime import UTC, datetime

import httpx
import pytest

from gridlens.analytics.queries import Analytics, Query
from gridlens.ingestion.client import EnergyClient
from gridlens.ingestion.schemas import parse
from gridlens.storage.database import upsert
from gridlens.storage.snapshots import manifest, writer


def payload():
    return {
        "endpoint": "price",
        "interval_minutes": 15,
        "unit": "EUR / MWh",
        "license": "CC BY 4.0",
        "data": [
            {"timestamp": "2026-01-01T00:00:00Z", "values": {"day_ahead_price": -5}},
            {"timestamp": "2026-01-01T00:15:00Z", "values": {"day_ahead_price": None}},
        ],
    }


def test_parser_preserves_missing_and_negative():
    rows, _ = parse(payload(), "DE-LU", "de", "run")
    assert rows[0][6] == -5 and rows[1][6] is None
    assert rows[0][3] == 15


@pytest.mark.parametrize(
    "change", ["duplicate", "gap", "nan", "unit", "license", "unknown", "naive", "granularity"]
)
def test_parser_rejects_invalid(change):
    data = copy.deepcopy(payload())
    if change == "duplicate":
        data["data"][1]["timestamp"] = data["data"][0]["timestamp"]
    if change == "gap":
        data["data"][1]["timestamp"] = "2026-01-01T01:00:00Z"
    if change == "nan":
        data["data"][0]["values"]["day_ahead_price"] = float("nan")
    if change == "unit":
        data["unit"] = "USD/MWh"
    if change == "license":
        data["license"] = "Private only"
    if change == "unknown":
        data["data"][0]["values"] = {"unknown": 10}
    if change == "naive":
        data["data"][0]["timestamp"] = "2026-01-01T00:00:00"
    if change == "granularity":
        data["interval_minutes"] = 5
    with pytest.raises(ValueError):
        parse(data, "DE-LU", "de", "run")


def test_retry_after_honored():
    count = 0

    def handler(request):
        nonlocal count
        count += 1
        return (
            httpx.Response(429, headers={"Retry-After": "42"})
            if count == 1
            else httpx.Response(200, json=payload())
        )

    sleeps = []
    client = EnergyClient(
        "https://example.test",
        httpx.Client(base_url="https://example.test", transport=httpx.MockTransport(handler)),
        sleeps.append,
    )
    assert client.fetch("price", {})["endpoint"] == "price"
    assert sleeps == [42]


def test_nonretryable_error():
    sleeps = []
    client = EnergyClient(
        "https://example.test",
        httpx.Client(
            base_url="https://example.test",
            transport=httpx.MockTransport(lambda r: httpx.Response(404)),
        ),
        sleeps.append,
    )
    with pytest.raises(httpx.HTTPStatusError):
        client.fetch("price", {})
    assert not sleeps


def test_failed_publish_preserves_previous(settings):
    previous = manifest(settings)
    with pytest.raises(RuntimeError):
        with writer(settings, "synthetic") as con:
            con.execute("DELETE FROM core.observations")
            raise RuntimeError("upstream failure")
    assert manifest(settings) == previous
    assert Analytics(settings).freshness()["coverage"]


def test_idempotent_upsert(settings):
    row = ("prices", "DE-LU", datetime(2026, 1, 1, tzinfo=UTC), 60, "price", "price", 99, "test")
    with writer(settings, "synthetic") as con:
        upsert(con, [row, row])
    rows = Analytics(settings).query(
        Query(start="2026-01-01", end="2026-01-01", granularity="hour")
    )["rows"]
    assert len(rows) == 6 and rows[0]["value"] == 99


def test_mode_cannot_mix(settings):
    with pytest.raises(ValueError):
        with writer(settings, "live"):
            pass


def full_payload(endpoint):
    from datetime import timedelta

    start = datetime(2026, 1, 1, tzinfo=UTC) - timedelta(hours=1)
    return {
        "endpoint": endpoint,
        "interval_minutes": 60,
        "unit": "EUR/MWh" if endpoint == "price" else "MW",
        "license": "CC BY 4.0",
        "data": [
            {
                "timestamp": (start + timedelta(hours=h)).isoformat(),
                "values": {"day_ahead_price": 10 + h}
                if endpoint == "price"
                else {"wind_onshore": 100, "load": 150},
            }
            for h in range(24)
        ],
    }


def test_pipeline_atomic_watermark_and_failure(tmp_path, monkeypatch):
    from datetime import date

    import duckdb

    from gridlens.config import Settings
    from gridlens.ingestion.pipeline import backfill

    s = Settings(data_dir=tmp_path, data_mode="live", markets=["DE-LU"], countries=["de"])
    monkeypatch.setattr(
        EnergyClient, "fetch", lambda self, endpoint, params: full_payload(endpoint)
    )
    backfill(s, date(2026, 1, 1), date(2026, 1, 1))
    first = manifest(s)
    backfill(s, date(2026, 1, 1), date(2026, 1, 1))
    second = manifest(s)
    assert first["records"] == second["records"] == 72
    con = duckdb.connect(str(s.data_dir / second["file"]), read_only=True)
    assert con.execute("SELECT count(*) FROM core.ingestion_watermarks").fetchone()[0] == 3
    con.close()

    def partial(self, endpoint, params):
        data = full_payload(endpoint)
        data["data"].pop()
        return data

    monkeypatch.setattr(EnergyClient, "fetch", partial)
    with pytest.raises(ValueError, match="Incomplete day"):
        backfill(s, date(2026, 1, 1), date(2026, 1, 1))
    assert manifest(s) == second
    assert "failed" in (s.data_dir / "failures.jsonl").read_text()
