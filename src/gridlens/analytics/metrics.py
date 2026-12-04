from datetime import timedelta
from statistics import StatisticsError, correlation
from zoneinfo import ZoneInfo

RENEWABLE = {"wind", "solar", "hydro", "biomass", "geothermal"}


def weighted_average(values):
    valid = [(v, d) for v, d in values if v is not None]
    duration = sum(d for _, d in valid)
    return sum(v * d for v, d in valid) / duration if duration else None


def pearson(pairs):
    if len(pairs) < 3:
        return None
    try:
        return correlation([p[0] for p in pairs], [p[1] for p in pairs])
    except StatisticsError:
        return None


def cheapest_windows(rows, hours, power_kw, timezone="UTC", operating_start=0, operating_end=24):
    """Evaluate interval-boundary starts; allow a partial final interval, never bridge gaps."""
    candidates = []
    for i, row in enumerate(rows):
        start = row["timestamp"]
        cursor = start
        remaining = hours * 60
        cost = 0
        for interval in rows[i:]:
            if interval["timestamp"] != cursor or interval["value"] is None:
                break
            minutes = min(interval["duration"], remaining)
            end = cursor + timedelta(minutes=minutes)
            # Check every covered minute in local time, including DST folds.
            if any(
                not operating_start
                <= (cursor + timedelta(minutes=m)).astimezone(ZoneInfo(timezone)).hour
                < operating_end
                for m in range(int(minutes))
            ):
                break
            cost += interval["value"] * power_kw / 1000 * minutes / 60
            cursor = end
            remaining -= minutes
            if remaining <= 1e-8:
                candidates.append(
                    {
                        "start": start.isoformat(),
                        "end": cursor.isoformat(),
                        "local_start": start.astimezone(ZoneInfo(timezone)).isoformat(),
                        "cost_eur": round(cost, 4),
                        "energy_mwh": hours * power_kw / 1000,
                    }
                )
                break
    if not candidates:
        return {"windows": [], "baseline_cost_eur": None, "eligible_windows": 0}
    baseline = sum(c["cost_eur"] for c in candidates) / len(candidates)
    selected = []
    for candidate in sorted(candidates, key=lambda x: x["cost_eur"]):
        if all(candidate["end"] <= s["start"] or candidate["start"] >= s["end"] for s in selected):
            candidate["savings_eur"] = round(baseline - candidate["cost_eur"], 4)
            selected.append(candidate)
        if len(selected) == 3:
            break
    return {"windows": selected, "baseline_cost_eur": baseline, "eligible_windows": len(candidates)}
