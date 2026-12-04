import json
import logging
import threading
import time
from collections import deque
from datetime import UTC, date, datetime, timedelta
from datetime import time as daytime
from typing import Literal

import duckdb
from pydantic import BaseModel, ConfigDict, Field, model_validator

from gridlens.analytics.metrics import cheapest_windows, pearson
from gridlens.config import MARKETS, Settings
from gridlens.storage.snapshots import manifest

log = logging.getLogger("gridlens.audit")
SLOTS = threading.BoundedSemaphore(4)
CONNECTION_LOCK = threading.Lock()


class Query(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dataset: Literal["prices", "generation", "load"] = "prices"
    markets: list[str] = Field(default_factory=lambda: ["DE-LU"], min_length=1, max_length=5)
    start: date = date(2026, 11, 24)
    end: date = date(2026, 11, 30)
    granularity: Literal["hour", "day", "total"] = "day"
    category: Literal[
        "all",
        "wind",
        "solar",
        "hydro",
        "biomass",
        "gas",
        "coal",
        "nuclear",
        "other",
        "storage",
        "geothermal",
    ] = "all"
    order: Literal["asc", "desc"] = "asc"
    limit: int = Field(5000, ge=1, le=5000)

    @model_validator(mode="after")
    def valid(self):
        if self.end < self.start or (self.end - self.start).days > 365:
            raise ValueError("Date range must be between 1 and 366 days")
        allowed = (
            set(MARKETS) if self.dataset == "prices" else {m["country"] for m in MARKETS.values()}
        )
        if len(set(self.markets)) != len(self.markets) or not set(self.markets) <= allowed:
            raise ValueError("Invalid or duplicate market identifiers for dataset")
        return self

    def bounds(self):
        return (
            datetime.combine(self.start, daytime.min, UTC),
            datetime.combine(self.end + timedelta(days=1), daytime.min, UTC),
        )


class WindowQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    bidding_zone: str = "DE-LU"
    start: date = date(2026, 11, 24)
    end: date = date(2026, 11, 30)
    hours: int = Field(4, ge=1, le=24)
    power_kw: float = Field(500, gt=0, le=1000000, allow_inf_nan=False)
    operating_start: int = Field(0, ge=0, le=23)
    operating_end: int = Field(24, ge=1, le=24)

    @model_validator(mode="after")
    def valid(self):
        Query(markets=[self.bidding_zone], start=self.start, end=self.end)
        if (self.end - self.start).days > 31 or self.operating_end <= self.operating_start:
            raise ValueError("Windows require at most 32 days and ordered operating hours")
        return self


class Analytics:
    def __init__(self, settings=None):
        self.settings = settings or Settings()

    def _read(self, sql, params=(), snapshot=None):
        """Only internal, allowlisted statements call this method. No user SQL route."""
        snap = snapshot or manifest(self.settings)
        started = time.monotonic()
        if not SLOTS.acquire(timeout=self.settings.query_timeout):
            raise ValueError("Query capacity exceeded; retry shortly")
        con = None
        timer = None
        try:
            with CONNECTION_LOCK:
                con = duckdb.connect(
                    str(self.settings.data_dir / snap["file"]),
                    read_only=True,
                    config={
                        "enable_external_access": "false",
                        "autoload_known_extensions": "false",
                        "autoinstall_known_extensions": "false",
                        "memory_limit": self.settings.memory_limit,
                        "threads": "2",
                    },
                )
                if not con.execute("SELECT current_setting('lock_configuration')").fetchone()[0]:
                    con.execute("SET allowed_configs=['TimeZone']")
                    con.execute("SET lock_configuration=true")
                con.execute("SET TimeZone='UTC'")
            timer = threading.Timer(self.settings.query_timeout, con.interrupt)
            timer.start()
            cursor = con.execute(sql, params)
            columns = [c[0] for c in cursor.description]
            return [dict(zip(columns, row)) for row in cursor.fetchall()]
        except duckdb.Error:
            raise ValueError("Query could not complete within resource limits") from None
        finally:
            if timer:
                timer.cancel()
                timer.join()
            if con:
                con.close()
            SLOTS.release()
            log.info(
                json.dumps(
                    {
                        "event": "analytical_query",
                        "latency_ms": round((time.monotonic() - started) * 1000, 2),
                    }
                )
            )

    def provenance(self, snap):
        return {
            "synthetic": snap["mode"] == "synthetic",
            "snapshot": snap["file"],
            "published_at": snap["published_at"],
            "timezone": "UTC",
            "source": "GridLens deterministic generator"
            if snap["mode"] == "synthetic"
            else "Energy-Charts.info",
            "license": "CC0-1.0"
            if snap["mode"] == "synthetic"
            else "CC BY 4.0; price attribution: Bundesnetzagentur | SMARD.de",
        }

    def datasets(self):
        snap = manifest(self.settings)
        return {
            "datasets": self._read(
                "SELECT *, CASE WHEN dataset='prices' THEN 'EUR/MWh' ELSE 'MW' END AS unit FROM analytics.metadata ORDER BY dataset,market",
                snapshot=snap,
            ),
            "coverage": self._read(
                "SELECT * FROM analytics.coverage ORDER BY dataset,market", snapshot=snap
            ),
            **self.provenance(snap),
        }

    def freshness(self):
        snap = manifest(self.settings)
        failures_path = self.settings.data_dir / "failures.jsonl"
        failures = []
        if failures_path.exists():
            with failures_path.open() as file:
                failures = [json.loads(line) for line in deque(file, maxlen=10)]
        return {
            "coverage": self._read("SELECT * FROM analytics.coverage", snapshot=snap),
            "recent_failed_runs": failures,
            "runs": self._read(
                "SELECT * FROM analytics.runs ORDER BY started_at DESC LIMIT 10", snapshot=snap
            ),
            **self.provenance(snap),
        }

    def query(self, q: Query, snapshot=None):
        snap = snapshot or manifest(self.settings)
        if q.limit > self.settings.max_rows:
            raise ValueError("Result limit exceeds server policy")
        start, end = q.bounds()
        bucket = (
            "NULL::TIMESTAMPTZ"
            if q.granularity == "total"
            else f"date_trunc('{q.granularity}',timestamp)"
        )
        category = "category" if q.dataset == "generation" else "'all'"
        where_category = "" if q.category == "all" else " AND category=?"
        params = [q.dataset, *q.markets, start, end]
        if q.category != "all":
            params.append(q.category)
        sql = f"""SELECT market,{bucket} AS bucket,{category} AS category,
            sum(value*duration)/nullif(sum(CASE WHEN value IS NOT NULL THEN duration END),0) AS value,
            sum(value*duration/60) AS energy_mwh,
            sum(CASE WHEN value IS NOT NULL THEN duration ELSE 0 END)/60.0 AS covered_hours,
            sum(CASE WHEN value<0 THEN duration ELSE 0 END)/60.0 AS negative_hours,
            sqrt(greatest(0,sum(value*value*duration)/nullif(sum(CASE WHEN value IS NOT NULL THEN duration END),0)
              -pow(sum(value*duration)/nullif(sum(CASE WHEN value IS NOT NULL THEN duration END),0),2))) AS volatility
            FROM (SELECT dataset,market,timestamp,duration,category,
                CASE WHEN count(value)=count(*) THEN sum(value) END AS value
                FROM analytics.observations GROUP BY dataset,market,timestamp,duration,category)
            WHERE dataset=? AND market IN ({",".join("?" for _ in q.markets)})
            AND timestamp>=? AND timestamp<? {where_category}
            GROUP BY 1,2,3 ORDER BY 2 {q.order},1,3 LIMIT ?"""
        rows = self._read(sql, [*params, q.limit + 1], snap)
        truncated = len(rows) > q.limit
        rows = rows[: q.limit]
        expected = (
            1
            if q.granularity == "hour"
            else 24
            if q.granularity == "day"
            else (end - start).total_seconds() / 3600
        )
        for row in rows:
            row["coverage"] = min(1, row["covered_hours"] / expected)
            if q.dataset == "prices":
                row.pop("energy_mwh")
        shares = []
        if q.dataset == "generation" and q.category == "all" and not truncated:
            groups = {}
            for row in rows:
                groups.setdefault((row["market"], row["bucket"]), []).append(row)
            for (market, bucket), group in groups.items():
                total = sum(r["energy_mwh"] or 0 for r in group)
                renewable = sum(
                    r["energy_mwh"] or 0
                    for r in group
                    if r["category"] in {"wind", "solar", "hydro", "biomass", "geothermal"}
                )
                shares.append(
                    {
                        "market": market,
                        "bucket": bucket,
                        "share": renewable / total
                        if total and all(r["coverage"] == 1 for r in group)
                        else None,
                        "coverage": min(r["coverage"] for r in group),
                    }
                )
        return {
            "renewable_generation_share": shares,
            "rows": rows,
            "unit": "EUR/MWh" if q.dataset == "prices" else "MW",
            "energy_unit": None if q.dataset == "prices" else "MWh",
            "start": start.isoformat(),
            "end_exclusive": end.isoformat(),
            "truncated": truncated,
            "coverage_note": "Coverage is per returned bucket and category. Absent buckets are missing, not zero.",
            **self.provenance(snap),
        }

    def windows(self, q: WindowQuery):
        snap = manifest(self.settings)
        start, end = Query(markets=[q.bidding_zone], start=q.start, end=q.end).bounds()
        rows = self._read(
            """SELECT timestamp,duration,value FROM analytics.observations
            WHERE dataset='prices' AND market=? AND timestamp>=? AND timestamp<? ORDER BY timestamp""",
            [q.bidding_zone, start, end],
            snap,
        )
        result = cheapest_windows(
            rows,
            q.hours,
            q.power_kw,
            MARKETS[q.bidding_zone]["timezone"],
            q.operating_start,
            q.operating_end,
        )
        return {
            **result,
            "unit": "EUR",
            "coverage": sum(r["duration"] for r in rows if r["value"] is not None)
            / (end - start).total_seconds()
            * 60,
            "baseline": "Mean cost of all eligible interval-boundary windows in the requested period",
            "limitations": "Historical wholesale energy only. Excludes grid fees, taxes, retail terms and operational constraints.",
            **self.provenance(snap),
        }

    def correlation(self, zone, start, end, category="wind"):
        snap = manifest(self.settings)
        p = self.query(Query(markets=[zone], start=start, end=end, granularity="hour"), snap)
        g = self.query(
            Query(
                dataset="generation",
                markets=[MARKETS[zone]["country"]],
                category=category,
                start=start,
                end=end,
                granularity="hour",
            ),
            snap,
        )
        if p["truncated"] or g["truncated"]:
            raise ValueError("Use a shorter range for hourly correlation")
        gen = {
            r["bucket"]: r["value"]
            for r in g["rows"]
            if r["coverage"] == 1 and r["value"] is not None
        }
        pairs = [
            (r["value"], gen[r["bucket"]])
            for r in p["rows"]
            if r["coverage"] == 1 and r["bucket"] in gen and r["value"] is not None
        ]
        expected = (date.fromisoformat(str(end)) - date.fromisoformat(str(start))).days * 24 + 24
        return {
            "pearson_r": pearson(pairs),
            "sample_count": len(pairs),
            "coverage": len(pairs) / expected,
            "start": str(start),
            "end": str(end),
            "pairs": [{"price": p, "generation_mw": g} for p, g in pairs],
            "method": "Pearson correlation of complete, aligned UTC hourly weighted means; correlation is not causation.",
            "units": {"price": "EUR/MWh", "generation": "MW"},
            **self.provenance(snap),
        }
