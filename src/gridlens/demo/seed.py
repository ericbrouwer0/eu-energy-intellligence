import math
from datetime import UTC, datetime, timedelta

from gridlens.config import MARKETS
from gridlens.storage.snapshots import writer

# Fixed dates and trigonometric signals make every checkout reproducible.
END = datetime(2026, 12, 1, tzinfo=UTC)
START = END - timedelta(days=90)


def seed(settings):
    with writer(settings, "synthetic") as con:
        con.execute("DELETE FROM core.observations")
        con.execute("DELETE FROM core.ingestion_runs")
        con.execute("INSERT INTO core.ingestion_runs VALUES ('seed',now(),now(),'success',0,NULL)")
        # SQL vectorization keeps first launch fast without a pandas dependency.
        for i, (zone, meta) in enumerate(MARKETS.items()):
            scale = [1, 0.28, 1.15, 0.20, 0.17][i]
            rows = []
            for h in range(90 * 24):
                ts = START + timedelta(hours=h)
                solar = max(0, math.sin((ts.hour - 6) * math.pi / 12))
                wind = 0.52 + 0.31 * math.sin(h / 47 + i * 0.35) + 0.1 * math.cos(h / 13)
                price = (
                    106
                    + i * 3
                    - wind * 82
                    - solar * 39
                    + 23 * math.cos((ts.hour - 19) * math.pi / 12)
                    + 10 * math.sin(h / 117)
                )
                if i == 2:
                    price -= 14
                rows.append(
                    ("prices", zone, ts, 60, "day_ahead_price", "price", round(price, 2), "seed")
                )
                generation = {
                    "wind": wind * 35000,
                    "solar": solar * 26000,
                    "hydro": 2400,
                    "biomass": 3900,
                    "nuclear": 28000 if i == 2 else 1500,
                    "gas": 12000 - wind * 5000,
                    "coal": 8500 if i == 0 else 1200,
                }
                for cat, power in generation.items():
                    rows.append(
                        (
                            "generation",
                            meta["country"],
                            ts,
                            60,
                            cat,
                            cat,
                            round(power * scale, 2),
                            "seed",
                        )
                    )
                rows.append(
                    (
                        "load",
                        meta["country"],
                        ts,
                        60,
                        "load",
                        "load",
                        round((49000 + 7000 * solar) * scale, 2),
                        "seed",
                    )
                )
            # Bulk JSON ingestion avoids row-by-row INSERT overhead.
            import json

            payload = json.dumps(
                [
                    dict(
                        zip(
                            [
                                "dataset",
                                "market",
                                "timestamp",
                                "duration",
                                "source_category",
                                "category",
                                "value",
                                "run_id",
                            ],
                            r,
                        )
                    )
                    for r in rows
                ],
                default=str,
            )
            con.execute(
                """INSERT INTO core.observations SELECT dataset,market,timestamp::TIMESTAMPTZ,
                duration,source_category,category,obs.value,run_id,now() FROM json_each(?) j,
                LATERAL (SELECT j.value->>'dataset' AS dataset,j.value->>'market' AS market,
                j.value->>'timestamp' AS timestamp,(j.value->>'duration')::INTEGER AS duration,
                j.value->>'source_category' AS source_category,j.value->>'category' AS category,
                (j.value->>'value')::DOUBLE AS value,j.value->>'run_id' AS run_id) obs""",
                [payload],
            )
            for dataset, market in [
                ("prices", zone),
                ("generation", meta["country"]),
                ("load", meta["country"]),
            ]:
                con.execute(
                    "INSERT OR REPLACE INTO core.market_metadata VALUES (?,?,?,?,?,?,?,?,?)",
                    [
                        dataset,
                        market,
                        meta["country"],
                        zone,
                        meta["name"],
                        meta["timezone"],
                        "GridLens deterministic generator",
                        "CC0-1.0",
                        True,
                    ],
                )
        con.execute("""INSERT OR REPLACE INTO core.ingestion_watermarks
            SELECT dataset,market,max(timestamp),now() FROM core.observations GROUP BY 1,2""")
        con.execute(
            "UPDATE core.ingestion_runs SET records_written=(SELECT count(*) FROM core.observations)"
        )
