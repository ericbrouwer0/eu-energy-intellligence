from datetime import UTC, datetime, timedelta

import pytest

from gridlens.config import Settings
from gridlens.storage.database import upsert
from gridlens.storage.snapshots import writer


@pytest.fixture
def settings(tmp_path):
    s = Settings(data_dir=tmp_path, token="test-secret")
    start = datetime(2026, 1, 1, tzinfo=UTC)
    rows = []
    for market, prices in [("DE-LU", [10, 20, -10, 0, 50, 60]), ("NL", [20, 30, 0, 10, 60, 70])]:
        for h, value in enumerate(prices):
            rows.append(
                ("prices", market, start + timedelta(hours=h), 60, "price", "price", value, "test")
            )
    for h in range(6):
        for source, value in [("wind", 10 + h * 10), ("gas", 60 - h * 5)]:
            rows.append(
                ("generation", "de", start + timedelta(hours=h), 60, source, source, value, "test")
            )
    with writer(s, "synthetic") as con:
        upsert(con, rows)
        con.execute("INSERT INTO core.ingestion_runs VALUES ('test',now(),now(),'success',24,NULL)")
        con.execute(
            "INSERT INTO core.market_metadata VALUES ('prices','DE-LU','de','DE-LU','Germany','Europe/Berlin','fixture','CC0-1.0',true)"
        )
    return s
