import duckdb

DDL = """
CREATE SCHEMA IF NOT EXISTS raw;
CREATE SCHEMA IF NOT EXISTS core;
CREATE SCHEMA IF NOT EXISTS analytics;
CREATE TABLE IF NOT EXISTS raw.responses(run_id VARCHAR, dataset VARCHAR, market VARCHAR, payload JSON);
CREATE TABLE IF NOT EXISTS core.observations(
 dataset VARCHAR, market VARCHAR, timestamp TIMESTAMPTZ, duration INTEGER,
 source_category VARCHAR, category VARCHAR, value DOUBLE,
 run_id VARCHAR, ingested_at TIMESTAMPTZ DEFAULT current_timestamp,
 PRIMARY KEY(dataset, market, timestamp, source_category), CHECK(duration IN (15,30,60)));
CREATE TABLE IF NOT EXISTS core.ingestion_runs(
 run_id VARCHAR PRIMARY KEY, started_at TIMESTAMPTZ, completed_at TIMESTAMPTZ,
 status VARCHAR, records_written BIGINT, error_message VARCHAR);
CREATE TABLE IF NOT EXISTS core.ingestion_watermarks(
 dataset VARCHAR, market VARCHAR, latest_successful_interval TIMESTAMPTZ,
 updated_at TIMESTAMPTZ DEFAULT current_timestamp, PRIMARY KEY(dataset,market));
CREATE TABLE IF NOT EXISTS core.market_metadata(
 dataset VARCHAR, market VARCHAR, country VARCHAR, bidding_zone VARCHAR, display_name VARCHAR,
 timezone VARCHAR, source VARCHAR, license VARCHAR, redistribution_allowed BOOLEAN,
 PRIMARY KEY(dataset,market));
CREATE OR REPLACE VIEW analytics.observations AS SELECT * FROM core.observations;
CREATE OR REPLACE VIEW analytics.coverage AS
 SELECT dataset,market,min(timestamp) AS first_interval,max(timestamp) AS latest_interval,
 count(*) AS observations,count(value) AS valid_observations,max(ingested_at) AS ingested_at
 FROM core.observations GROUP BY dataset,market;
CREATE OR REPLACE VIEW analytics.metadata AS SELECT * FROM core.market_metadata;
CREATE OR REPLACE VIEW analytics.runs AS SELECT * FROM core.ingestion_runs;
"""


def initialize(path):
    con = duckdb.connect(str(path))
    con.execute("SET TimeZone='UTC'")
    con.execute(DDL)
    con.execute(DOMAIN_DDL)
    for period in ("hour", "day"):
        con.execute(f"""CREATE OR REPLACE VIEW analytics.prices_{"hourly" if period == "hour" else "daily"} AS
            SELECT market,date_trunc('{period}',timestamp) AS bucket,
            sum(value*duration)/nullif(sum(CASE WHEN value IS NOT NULL THEN duration END),0) AS price_eur_mwh,
            sum(CASE WHEN value IS NOT NULL THEN duration ELSE 0 END)/60.0 AS covered_hours
            FROM core.observations WHERE dataset='prices' GROUP BY 1,2""")
        con.execute(f"""CREATE OR REPLACE VIEW analytics.generation_{"hourly" if period == "hour" else "daily"} AS
            SELECT market,date_trunc('{period}',timestamp) AS bucket,category,
            sum(value*duration/60.0) AS energy_mwh
            FROM core.observations WHERE dataset='generation' GROUP BY 1,2,3""")
    return con


def upsert(con, rows):
    if rows:
        con.executemany(
            """INSERT INTO core.observations
        (dataset,market,timestamp,duration,source_category,category,value,run_id)
        VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(dataset,market,timestamp,source_category)
        DO UPDATE SET duration=excluded.duration, category=excluded.category,
        value=excluded.value,run_id=excluded.run_id,ingested_at=now()""",
            rows,
        )


# The physical fact table keeps ingestion uniform; named views expose domain schemas.
DOMAIN_DDL = """
CREATE OR REPLACE VIEW core.electricity_prices AS
 SELECT market AS bidding_zone,timestamp AS interval_start_utc,duration AS interval_duration_minutes,
 value AS price_eur_mwh,run_id AS ingestion_run_id,ingested_at FROM core.observations WHERE dataset='prices';
CREATE OR REPLACE VIEW core.electricity_generation AS
 SELECT market AS country,timestamp AS interval_start_utc,duration AS interval_duration_minutes,
 source_category,category AS normalised_category,value AS generation_mw,run_id AS ingestion_run_id,ingested_at
 FROM core.observations WHERE dataset='generation';
CREATE OR REPLACE VIEW core.electricity_load AS
 SELECT market AS country,timestamp AS interval_start_utc,duration AS interval_duration_minutes,
 value AS load_mw,run_id AS ingestion_run_id,ingested_at FROM core.observations WHERE dataset='load';
CREATE OR REPLACE VIEW analytics.generation_mix AS
 SELECT market,category,sum(value*duration/60.0) AS energy_mwh
 FROM core.observations WHERE dataset='generation' GROUP BY 1,2;
CREATE OR REPLACE VIEW analytics.renewable_share AS
 SELECT market,sum(CASE WHEN category IN ('wind','solar','hydro','biomass','geothermal')
 THEN energy_mwh ELSE 0 END)/nullif(sum(energy_mwh),0) AS renewable_share
 FROM analytics.generation_mix GROUP BY 1;
CREATE OR REPLACE VIEW analytics.market_comparisons AS
 SELECT market,sum(value*duration)/nullif(sum(CASE WHEN value IS NOT NULL THEN duration END),0) AS price_eur_mwh,
 sum(CASE WHEN value<0 THEN duration ELSE 0 END)/60.0 AS negative_price_hours,
 sqrt(greatest(0,sum(value*value*duration)/nullif(sum(CASE WHEN value IS NOT NULL THEN duration END),0)
 -pow(sum(value*duration)/nullif(sum(CASE WHEN value IS NOT NULL THEN duration END),0),2))) AS volatility_eur_mwh
 FROM core.observations WHERE dataset='prices' GROUP BY 1;
"""
