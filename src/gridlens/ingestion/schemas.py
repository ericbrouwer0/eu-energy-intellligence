from datetime import UTC

from pydantic import AwareDatetime, BaseModel, Field, model_validator

CATEGORIES = {
    "wind_onshore": "wind",
    "wind_offshore": "wind",
    "solar": "solar",
    "hydro_run_of_river": "hydro",
    "hydro_water_reservoir": "hydro",
    "biomass": "biomass",
    "geothermal": "geothermal",
    "nuclear": "nuclear",
    "fossil_gas": "gas",
    "fossil_brown_coal_lignite": "coal",
    "fossil_hard_coal": "coal",
    "fossil_oil": "other",
    "fossil_coal_derived_gas": "other",
    "others": "other",
    "other": "other",
    "waste": "other",
    "hydro_pumped_storage": "storage",
    "battery_storage": "storage",
    "battery": "storage",
}
IGNORED = {
    "hydro_pumped_storage_consumption",
    "cross_border_electricity_trading",
    "residual_load",
    "renewable_share_of_load",
    "renewable_share_of_generation",
    "fossil_gas_consumption",
    "battery_storage_consumption",
    "cross_border_electricity_flow",
}


class Record(BaseModel):
    timestamp: AwareDatetime
    values: dict[str, float | None]


class Envelope(BaseModel):
    endpoint: str
    interval_minutes: int
    unit: str
    license: str
    data: list[Record] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_records(self):
        import math

        if self.interval_minutes not in (15, 30, 60):
            raise ValueError("Unsupported or mixed resolution; request smaller date chunks")
        timestamps = [r.timestamp.astimezone(UTC) for r in self.data]
        if timestamps != sorted(set(timestamps)):
            raise ValueError("Duplicate or unordered timestamps")
        for a, b in zip(timestamps, timestamps[1:]):
            if (b - a).total_seconds() != self.interval_minutes * 60:
                raise ValueError("Missing intervals or changing granularity")
        expected_keys = set(self.data[0].values)
        for row in self.data:
            if set(row.values) != expected_keys:
                raise ValueError("Missing or changing series keys")
            if row.timestamp.minute % self.interval_minutes or row.timestamp.second:
                raise ValueError("Intervals must align to hour boundaries")
            if any(v is not None and not math.isfinite(v) for v in row.values.values()):
                raise ValueError("Non-finite observation")
        if not self.license.startswith("CC BY 4.0"):
            raise ValueError("Dataset license is not approved for redistribution")
        return self


def parse(payload, zone, country, run_id):
    envelope = Envelope.model_validate(payload)
    if payload.get("country", country) != country or (
        envelope.endpoint == "price" and payload.get("bidding_zone", zone) != zone
    ):
        raise ValueError("Response market does not match request")
    rows = []
    if envelope.endpoint == "price" and envelope.unit.replace(" ", "") != "EUR/MWh":
        raise ValueError("Unexpected price unit")
    if envelope.endpoint == "public_power" and envelope.unit != "MW":
        raise ValueError("Unexpected power unit")
    if envelope.endpoint not in ("price", "public_power"):
        raise ValueError("Unsupported endpoint")
    for record in envelope.data:
        for source, value in record.values.items():
            if envelope.endpoint == "price":
                if source != "day_ahead_price":
                    raise ValueError("Unexpected price category")
                dataset, market, category = "prices", zone, "price"
            elif source == "load":
                dataset, market, category = "load", country, "load"
            elif source in CATEGORIES:
                dataset, market, category = "generation", country, CATEGORIES[source]
            elif source in IGNORED:
                continue
            else:
                raise ValueError("Unmapped generation category: " + source)
            if dataset != "prices" and value is not None and value < 0:
                raise ValueError("Negative generation or load requires explicit source review")
            rows.append(
                (
                    dataset,
                    market,
                    record.timestamp.astimezone(UTC),
                    envelope.interval_minutes,
                    source,
                    category,
                    value,
                    run_id,
                )
            )
    if not rows:
        raise ValueError("No usable observations")
    return rows, envelope
