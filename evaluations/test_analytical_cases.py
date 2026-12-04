"""Known-answer deterministic numerical evaluations. No external agent is involved."""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from gridlens.analytics.metrics import cheapest_windows, pearson, weighted_average
from gridlens.analytics.queries import Analytics, Query, WindowQuery
from gridlens.storage.database import upsert
from gridlens.storage.snapshots import writer


@pytest.mark.parametrize(
    "values,expected",
    [
        ([(10, 60), (30, 60)], 20),
        ([(10, 15), (30, 45)], 25),
        ([(None, 60), (30, 60)], 30),
        ([(None, 60)], None),
        ([(-40, 30), (20, 30)], -10),
        ([(0, 15), (0, 60)], 0),
        ([(100, 15), (0, 15), (50, 30)], 50),
    ],
    ids=[
        "equal-price-weight",
        "mixed-interval-weight",
        "missing-not-zero",
        "all-missing",
        "negative-price-valid",
        "zero-valid",
        "mixed-granularity",
    ],
)
def test_weighted(values, expected):
    assert weighted_average(values) == expected


@pytest.mark.parametrize(
    "pairs,expected",
    [
        ([(1, 2), (2, 4), (3, 6)], 1),
        ([(1, 6), (2, 4), (3, 2)], -1),
        ([(1, 2), (2, 2), (3, 2)], None),
        ([(1, 2), (2, 3)], None),
        ([(1, 1), (2, 0), (3, 1)], 0),
    ],
    ids=[
        "positive-correlation",
        "inverse-correlation",
        "constant-undefined",
        "too-few-samples",
        "zero-correlation",
    ],
)
def test_correlation(pairs, expected):
    result = pearson(pairs)
    assert result is None if expected is None else result == pytest.approx(expected)


def rows(values, durations=None):
    timestamp = datetime(2026, 1, 1, tzinfo=UTC)
    out = []
    for value, duration in zip(values, durations or [60] * len(values)):
        out.append({"timestamp": timestamp, "duration": duration, "value": value})
        timestamp += timedelta(minutes=duration)
    return out


def test_cheapest_contiguous_cost():
    result = cheapest_windows(rows([100, 20, 10, 30, 100]), 2, 500)
    assert result["windows"][0]["cost_eur"] == 15
    assert result["windows"][0]["energy_mwh"] == 1
    assert result["baseline_cost_eur"] == 40.0


def test_missing_window_excluded():
    result = cheapest_windows(rows([10, None, 10]), 2, 500)
    assert result["eligible_windows"] == 0


def test_gap_never_bridged():
    data = rows([1, 1, 1])
    data.pop(1)
    assert cheapest_windows(data, 2, 500)["windows"] == []


def test_mixed_window_intervals():
    assert (
        cheapest_windows(rows([10, 20, 30], [15, 15, 30]), 1, 1000)["windows"][0]["cost_eur"]
        == 22.5
    )


def test_partial_final_interval():
    data = rows([10, 20, 40], [30, 60, 60])
    assert cheapest_windows(data, 1, 1000)["windows"][0]["cost_eur"] == 15


def test_operating_restrictions():
    result = cheapest_windows(rows([1, 20, 30]), 1, 1000, "UTC", 1, 3)
    assert result["windows"][0]["cost_eur"] == 20


def test_negative_cost():
    assert cheapest_windows(rows([-10, -20]), 2, 500)["windows"][0]["cost_eur"] == -15


@pytest.mark.parametrize("day,expected_hours", [("2026-03-29", 23), ("2026-10-25", 25)])
def test_dst_local_day(day, expected_hours):
    start = datetime.fromisoformat(day).replace(tzinfo=ZoneInfo("Europe/Amsterdam"))
    end = start + timedelta(days=1)
    assert (end.astimezone(UTC) - start.astimezone(UTC)).total_seconds() / 3600 == expected_hours
    data = [
        {"timestamp": start.astimezone(UTC) + timedelta(hours=i), "duration": 60, "value": 10}
        for i in range(expected_hours)
    ]
    result = cheapest_windows(data, 4, 500, "Europe/Amsterdam")
    assert result["eligible_windows"] == expected_hours - 3
    assert result["windows"][0]["cost_eur"] == 20


def test_query_mean_and_coverage(settings):
    row = Analytics(settings).query(
        Query(start="2026-01-01", end="2026-01-01", granularity="total")
    )["rows"][0]
    assert row["value"] == pytest.approx(130 / 6)
    assert row["coverage"] == 0.25
    assert row["negative_hours"] == 1


def test_market_comparison(settings):
    result = Analytics(settings).query(
        Query(markets=["DE-LU", "NL"], start="2026-01-01", end="2026-01-01", granularity="total")
    )
    assert result["rows"][1]["value"] - result["rows"][0]["value"] == pytest.approx(10)


def test_generation_energy_and_renewable_share(settings):
    result = Analytics(settings).query(
        Query(
            dataset="generation",
            markets=["de"],
            start="2026-01-01",
            end="2026-01-01",
            granularity="total",
        )
    )
    energy = {r["category"]: r["energy_mwh"] for r in result["rows"]}
    assert energy["wind"] == 210
    assert energy["wind"] / sum(energy.values()) == pytest.approx(210 / 495)


def test_normalized_sources_sum_not_average(settings):
    with writer(settings, "synthetic") as con:
        upsert(
            con,
            [
                (
                    "generation",
                    "de",
                    datetime(2026, 1, 1, tzinfo=UTC),
                    60,
                    "wind_offshore",
                    "wind",
                    20,
                    "test",
                )
            ],
        )
    result = Analytics(settings).query(
        Query(
            dataset="generation",
            markets=["de"],
            category="wind",
            start="2026-01-01",
            end="2026-01-01",
            granularity="hour",
        )
    )
    assert result["rows"][0]["value"] == 30
    assert result["rows"][0]["coverage"] == 1


def test_window_service(settings):
    result = Analytics(settings).windows(
        WindowQuery(start="2026-01-01", end="2026-01-01", hours=2, power_kw=500)
    )
    assert result["windows"][0]["cost_eur"] == -5
    assert result["coverage"] == 0.25
