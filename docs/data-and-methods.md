# Source verification and methods

Inspected 4 December 2026:

- [Energy-Charts OpenAPI](https://api.energy-charts.info/openapi.json)
- [Energy-Charts API](https://api.energy-charts.info/)
- [Publishing notes](https://energy-charts.info/publishing-notes.html)
- [Official MCP Python SDK 1.x](https://github.com/modelcontextprotocol/python-sdk/tree/v1.x)

The API advertises v2.0, with v2 counterparts for public endpoints. Responses have timezone-aware ISO timestamps, interval_minutes, units, series descriptions, data records, source license and actual availability metadata. v1 parallel arrays are not used; the v2 parser validates equal series key sets, unique ordered timestamps, interval spacing and finite values.

## Markets and licensing

| Price zone | Generation country | Timezone | Price license in current documentation |
| --- | --- | --- | --- |
| DE-LU | de | Europe/Berlin | CC BY 4.0, Bundesnetzagentur / SMARD.de |
| NL | nl | Europe/Amsterdam | CC BY 4.0, Bundesnetzagentur / SMARD.de |
| FR | fr | Europe/Paris | CC BY 4.0, Bundesnetzagentur / SMARD.de |
| BE | be | Europe/Brussels | CC BY 4.0, Bundesnetzagentur / SMARD.de |
| AT | at | Europe/Vienna | CC BY 4.0, Bundesnetzagentur / SMARD.de |

Public power is documented under the API's default CC BY 4.0 license, attributed to Energy-Charts.info. The client also checks the actual response license before ingestion. Other price zones can carry explicit restrictions on commercial use and redistribution; they are not enabled.

Verification used small requests for 1 January 2025, not a bulk historical download. German and Dutch price responses contained 24 hourly observations in EUR/MWh; power responses used 96 quarter-hour timestamps in MW. German prices included zero and negative values. The format supports null observations. Sample responses were kept outside the repository and are not redistributed. All five price markets and all five power countries were successfully parsed. French and Belgian power samples were hourly; Austrian power was quarter-hourly. Belgium also supplied a battery output series, now explicitly mapped to storage. The optional smoke script prints only counts, resolution and licensing.

The OpenAPI documents a default limit of two requests per minute, with endpoint-specific burst limits and dynamic throttling. GridLens uses sequential requests and a 31-second endpoint spacing. A 429 Retry-After value takes precedence over shorter backoff delays. Public limits make long multi-market histories slow.

The schema does not establish a guaranteed uniform earliest available date for every market. Requests are checked against the requested complete local day. Source 404s, missing boundary intervals or nulls prevent publication. Do not infer universal historical availability from one successful day.

## Definitions

All stored timestamps are UTC interval starts. For ingestion only, a date denotes a calendar day in the reviewed market timezone. The expected day length is computed in UTC after converting both local midnights, so spring and autumn transitions have 23 and 25 hours respectively.

A weighted mean is `sum(value * interval_minutes) / sum(valid interval_minutes)`. A null observation contributes to neither term. Coverage accompanies the result. Entirely absent buckets are absent, not zero. The dashboard requires complete generation coverage before showing renewable share.

Normalized generation combines distinct source categories, such as wind onshore and offshore, at a timestamp before calculating means. Energy is `generation_mw * duration / 60`. The denominator includes all mapped generation, including pumped-storage output and battery output. Storage charging, cross-border trading, residual load and upstream percentage aggregates are excluded. Hydro excludes pumped storage in the renewable numerator. Waste is conservatively classified as other rather than wholly renewable.

The cheapest-window baseline is the arithmetic mean cost of **all eligible interval-boundary starts** in the requested period with the same power, duration and operating restrictions. Recommendations are the three cheapest non-overlapping windows. Savings are reported in euros, including when prices or baseline costs are negative. There is no misleading percentage saving against a negative baseline.

The source mapping is explicit in `src/gridlens/ingestion/schemas.py`. Unknown categories cause a visible ingestion failure and require review. Nulls fail live publication conservatively, although the analytical service and fixtures handle missing observations correctly.
