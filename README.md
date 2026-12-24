# open-weather-mcp

English | [简体中文](README.zh-CN.md)

[Changelog](CHANGELOG.md) · [Draft v0.2.0 release notes](docs/releases/v0.2.0.md)

Open-source weather data MCP server for AI agents — current conditions,
forecasts, historical climate data, and hourly weather in the variables a
building energy model actually consumes.

Useful for any agent that needs weather: HVAC sizing, load estimation,
solar analysis, or just "do I need a jacket".

- **Data**: [Open-Meteo](https://open-meteo.com) — no key required for the rate-limited, non-commercial API
  (forecast, ERA5 archive from 1940, CMIP6 climate projections).
- **Runtime**: Python 3.10+ and stdio. Windows installs include `tzdata`.
- **Plain-language locations**: pass a place name (`"San Jose, California"`,
  `"Shanghai"`) or exact coordinates for a simulation site.
- **Token-efficient by default**: `get_forecast`, `get_historical_weather`,
  `get_simulation_weather` and `get_climate_projection` return compact
  aggregates (`detail: "summary"` — per-day, or per-month for long ranges)
  instead of raw hourly arrays; pass `detail: "full"` for the raw series.

## Tools

| Tool | What it returns |
|---|---|
| `geocode_location` | Place name → coordinates, country, timezone |
| `get_current_weather` | Temperature, humidity, wind, pressure, precipitation, cloud cover |
| `get_forecast` | Hourly + daily forecast, 1–16 days, incl. solar radiation |
| `get_historical_weather` | ERA5 reanalysis for a date range (daily or hourly) |
| `get_simulation_weather` | Hourly dry-bulb, humidity, dew point, wind, pressure, global/direct/diffuse solar, precipitation, cloud cover + heating/cooling degree-days |
| `export_epw_weather` | A ready-to-load **EPW** file (8760 h, or 8784 h in leap years) for EnergyPlus / OpenStudio / DesignBuilder |
| `export_tmy_epw_weather` | Typical-year EPW assembled from ERA5 months by simplified weighted Finkelstein–Schafer scoring |
| `get_climate_projection` | Downscaled CMIP6 daily data (1950–2050) for future-climate analysis |

`get_simulation_weather` is the energy-simulation workhorse: give it a site
and a date range and it returns the hourly series an EnergyPlus/OpenStudio
model needs, plus degree-days at your chosen base temperatures for quick
HVAC sanity checks.

`export_epw_weather` writes actual-year data (`models=era5`) to an **EPW** file with
eight header lines and 35 fields per hourly row.

`export_tmy_epw_weather` assembles an **8,760-hour typical year** from
ERA5 grid data (defaulting to the last ten complete years). For each
calendar month it compares daily distributions with the pool of eligible
years using simplified weighted Finkelstein–Schafer scoring. Daily global
horizontal irradiation accounts for 12 of 24 weight units. Dry-bulb
temperature, dew point and wind speed each account for four. The lowest
score wins, with the earliest year breaking exact ties. The result and file
header identify each source year.

This procedure omits TMY3 persistence screening and joins months without
smoothing, so abrupt changes can occur at month boundaries. Use the
prescribed weather file for compliance.

**Horizontal infrared** in both exports (EPW field 13) is a clear-sky
estimate derived from dry-bulb and dew-point temperatures using
[Clark and Allen emissivity](https://bigladdersoftware.com/epx/docs/24-1/engineering-reference/climate-calculations.html).
It omits cloud correction and can underestimate downward radiation under
cloudy skies. A missing temperature yields the EPW missing code `9999`.

## Hourly simulation and archive timestamps

Hourly history and both simulation modes use ISO 8601 hour starts in local
standard time (00:00–23:00). Both detail modes report `time_basis` and
`utc_offset_seconds`. The offset is fixed for the requested start year.
TMY uses the final record year's standard offset across all source years.
For example, with Vancouver's 2027 rules (UTC−7), even older source months
use UTC−7. Actual-year exports use the start year. The response and EPW
comments identify the time zone, offset, policy and year.

- `iana_monthly_standard_mode` takes the most common standard offset across
  twelve monthly samples, preserving historical IANA rules.
- `morocco_annual_2026c` applies to Africa/Casablanca and Africa/El_Aaiun
  from 2018. Following [IANA 2026c](https://data.iana.org/time-zones/tzdb/NEWS),
  the prevailing annual base is UTC+0 in 2018, UTC+1 in 2019–2026 and UTC+0
  from 2027. This fixed simulation clock ignores Ramadan changes and the sign
  convention used by the installed database. Earlier years use IANA history.

If IANA rules are unavailable, install `tzdata` before running from source.
At the 16-day limit, simulation forecasts request the missing interval
endpoints by hour. Fractional time zones can require a rolling forecast
if the explicit date exceeds the provider's limit. Unavailable samples
remain null and are counted in `missing_hours`.
Temperature and wind are sampled at the label. Precipitation and radiation
cover the following hour, so the upstream midnight total belongs to 23:00
on the previous day. EPW keeps its end labels (1–24).

Missing hours stay null in full results. Summary statistics use available
samples and include a per-variable `missing` count when incomplete. A partial
precipitation sum covers observed hours only. Wind direction uses a circular
mean in degrees, or null when the directions cancel.

## Weather data checks

Both EPW tools require consecutive hourly timestamps and aligned source columns.
An empty or entirely missing column, an invalid measurement or a gap stops the
export before writing. Individual nulls use EPW missing codes. Check
`quality.status` and `quality.missing_values` for coverage of the exported rows.
TMY candidates require complete days for all four scoring variables throughout
the month and at least two eligible years per month. Source years must share
the same site metadata and standard offset.

Simulation degree-days use valid temperatures only. Compare
`temperature_coverage.valid_hours` with `expected_hours` before using totals.

## Chinese locations and filenames

For names containing Han characters, the default search language is `zh`.
Other queries default to `en`. Set `language` in `geocode_location` to override
this choice. Try `上海`, `上海市`, `中国上海` or `上海，中国`. Chinese city
searches try the short name first and can retry with 市 after an empty
result. Automatic lookup uses the first match. For ambiguous names, inspect
`geocode_location` results and pass the intended coordinates.

The example scripts keep Chinese characters in generated names, such as
`上海-2024.epw` and `深圳-tmy.epw`. MCP calls still require `output_path`
to save a file.

## EPW export settings

For both export tools, pass a filename such as `"output_path": "berlin-2024.epw"`.
Absolute paths and subdirectories are no longer accepted. The server returns the
saved path. Omit `output_path` for inline text.

- Files go to `~/weather` on the server by default. Set `OPEN_WEATHER_MCP_EXPORT_DIR`
  in the server environment to a private absolute directory without symlinks.
  An empty value disables disk exports. Use a filesystem supporting hard links
  for atomic creation without overwriting.
- Existing files are preserved by default. Only pass `"overwrite": true` after
  the user approves replacing that file. The server does not prompt separately.
- Choose a completed year or an inclusive date range up to one year. Simulation
  requests require both historical dates or forecast options. Specify a place
  name or a complete coordinate pair. Unknown arguments are rejected.

## Install

```bash
pip install git+https://github.com/kirkzheng01/open-weather-mcp.git
# or, from a clone:
pip install .
```

Or run without installing:

```bash
PYTHONPATH=src python3 -m open_weather_mcp
```

## Use with an MCP client

Claude Code:

```bash
claude mcp add open-weather -- open-weather-mcp
```

Claude Desktop / Cursor / other stdio clients:

```json
{
  "mcpServers": {
    "open-weather": {
      "command": "open-weather-mcp"
    }
  }
}
```

Then ask your agent things like:

- "What's the weather in San Jose right now?"
- "Get hourly simulation weather for Phoenix, AZ for July 2025 and tell me
  the cooling degree-days."
- "Compare January heating degree-days in Chicago vs. Seattle over the
  last five years."

## MCP sessions and recovery

The stdio server accepts one UTF-8 JSON-RPC message per line (up to 1 MiB
including the newline). It negotiates `2025-11-25`, `2025-06-18` and
`2024-11-05`, offering `2025-11-25` for other versions. Clients must finish
`initialize` and send `notifications/initialized` before listing or calling
tools. Ping remains available throughout. A malformed line returns a JSON-RPC
error and the session continues. Tool execution failures use `isError`.

Tools run serially with up to eight outstanding calls per connection.
Requests can finish out of order relative to ping and list responses.
For TMY progress, include `_meta.progressToken` in the call parameters.
Send `notifications/cancelled` with `params.requestId` to cancel a queued
or running call. Cancellation is cooperative. An active HTTP read may finish
before cancellation takes effect, and published files are not rolled back.

The client retries an individual GET once on timeouts, connection failures
such as resets, or HTTP 502/503/504. HTTP 429 returns rate-limit guidance
without an automatic retry. Error messages include a bounded Open-Meteo
reason when available. File publication is never retried automatically.

## Examples

- [`examples/epw-quickstart.md`](examples/epw-quickstart.md) — generate an
  EPW for any site and load it in EnergyPlus / OpenStudio / DesignBuilder,
  including actual-year vs. TMY guidance.
- [`examples/export_epw.py`](examples/export_epw.py) — the same export as a
  plain script, no MCP client needed.
- [`examples/export_tmy.py`](examples/export_tmy.py) — TMY typical-year
  EPW as a plain script, printing the source year chosen for each month.

## Development

```bash
python3 -m pytest tests/
```

## License

The [MIT license](LICENSE) covers this project's code. Keep its copyright
and permission notice when redistributing copies or substantial portions.

The server calls Open-Meteo's **non-commercial, rate-limited free API**.
Review the [terms](https://open-meteo.com/en/terms) before deployment.
Commercial API use requires a [commercial plan](https://open-meteo.com/en/pricing)
and integration with customer endpoints and an API key, which this version lacks.

[Open-Meteo API data](https://open-meteo.com/en/licence) is available under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), which allows
commercial reuse with attribution. When displaying results, link to
[Open-Meteo](https://open-meteo.com/) next to the data. When sharing, retain
the source credits, license link and modification notices, and describe
further changes. Each tool returns an `attribution` string. Both EPW exports
also carry it in `COMMENTS 2`. Summaries aggregate values, EPW conversion
changes units and timestamps, and TMY files combine selected months.

- Historical data and EPW files use [ECMWF ERA5](https://doi.org/10.24381/cds.adbb2d47).
  Generated using Copernicus Climate Change Service information.
- Place searches use [GeoNames](https://www.geonames.org/) via
  [Open-Meteo Geocoding](https://open-meteo.com/en/docs/geocoding-api).
- Credit [CMIP6](https://pcmdi.llnl.gov/CMIP6/TermsOfUse) and
  [Open-Meteo](https://open-meteo.com/en/docs/climate-api) for projections.
  Use the returned `models` field to identify and cite the models used.
