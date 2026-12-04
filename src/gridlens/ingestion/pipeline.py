import json
from datetime import UTC, date, datetime, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

from gridlens.config import MARKETS
from gridlens.ingestion.client import EnergyClient
from gridlens.ingestion.schemas import parse
from gridlens.storage.database import upsert
from gridlens.storage.snapshots import writer


def backfill(settings, start, end):
    if settings.data_mode != "live":
        raise ValueError("Set GRIDLENS_DATA_MODE=live and use a separate data directory")
    if end < start or (end - start).days > 3660:
        raise ValueError("Backfill range must be ordered and no longer than ten years")
    if not set(settings.markets) <= set(MARKETS):
        raise ValueError("Only reviewed markets may be enabled")
    if not set(settings.countries) <= {m["country"] for m in MARKETS.values()}:
        raise ValueError("Only reviewed countries may be enabled")
    run = uuid4().hex
    client = EnergyClient(settings.api_base_url)
    try:
        with writer(settings, "live") as con:
            con.execute(
                "INSERT INTO core.ingestion_runs VALUES (?,now(),NULL,?,0,NULL)", [run, "running"]
            )
            total = 0
            day = start
            while day <= end:
                # Daily chunks cannot straddle a source resolution transition.
                jobs = [("price", "bzn", zone, zone, MARKETS[zone]) for zone in settings.markets]
                for country in settings.countries:
                    zone, meta = next((z, m) for z, m in MARKETS.items() if m["country"] == country)
                    jobs.append(("public_power", "country", country, zone, meta))
                for endpoint, key, market, zone, meta in jobs:
                    payload = client.fetch(
                        endpoint,
                        {key: market, "start": day.isoformat(), "end": day.isoformat()},
                    )
                    rows, envelope = parse(payload, zone, meta["country"], run)
                    local_start = datetime.combine(
                        day, datetime.min.time(), ZoneInfo(meta["timezone"])
                    )
                    lower = local_start.astimezone(UTC)
                    upper = (local_start + timedelta(days=1)).astimezone(UTC)
                    if (
                        envelope.data[0].timestamp != lower
                        or envelope.data[-1].timestamp
                        + timedelta(minutes=envelope.interval_minutes)
                        != upper
                    ):
                        raise ValueError("Incomplete day; snapshot remains unpublished")
                    con.execute("BEGIN")
                    try:
                        con.execute(
                            "INSERT INTO raw.responses VALUES (?,?,?,?)",
                            [run, endpoint, market, json.dumps(payload)],
                        )
                        for dataset, identifier in sorted({(r[0], r[1]) for r in rows}):
                            con.execute(
                                "DELETE FROM core.observations WHERE dataset=? AND market=? AND timestamp>=? AND timestamp<?",
                                [dataset, identifier, lower, upper],
                            )
                        upsert(con, rows)
                        for dataset, identifier in sorted({(r[0], r[1]) for r in rows}):
                            con.execute(
                                "INSERT OR REPLACE INTO core.market_metadata VALUES (?,?,?,?,?,?,?,?,?)",
                                [
                                    dataset,
                                    identifier,
                                    meta["country"],
                                    zone,
                                    meta["name"],
                                    meta["timezone"],
                                    "Energy-Charts.info",
                                    envelope.license,
                                    True,
                                ],
                            )
                            # Only complete numeric series can advance a watermark.
                            subset = [r for r in rows if r[0] == dataset]
                            if any(r[6] is None for r in subset):
                                raise ValueError(
                                    "Missing observations; snapshot remains unpublished"
                                )
                            con.execute(
                                """INSERT INTO core.ingestion_watermarks VALUES (?,?,?,now())
                                ON CONFLICT(dataset,market) DO UPDATE SET
                                latest_successful_interval=greatest(core.ingestion_watermarks.latest_successful_interval,excluded.latest_successful_interval),updated_at=now()""",
                                [dataset, identifier, max(r[2] for r in subset)],
                            )
                        con.execute("COMMIT")
                    except Exception:
                        con.execute("ROLLBACK")
                        raise
                    total += len(rows)
                day += timedelta(days=1)
            con.execute(
                "UPDATE core.ingestion_runs SET completed_at=now(),status='success',records_written=? WHERE run_id=?",
                [total, run],
            )
    except Exception as error:
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        with (settings.data_dir / "failures.jsonl").open("a") as f:
            f.write(
                json.dumps(
                    {
                        "run_id": run,
                        "at": datetime.now(UTC).isoformat(),
                        "status": "failed",
                        "error_type": type(error).__name__,
                    }
                )
                + "\n"
            )
        raise
    finally:
        client.client.close()


def sync(settings):
    end = date.today() - timedelta(days=1)
    backfill(settings, end - timedelta(days=settings.refresh_days - 1), end)
