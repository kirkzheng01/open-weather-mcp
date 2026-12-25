# open-weather-mcp

<!-- mcp-name: io.github.kirkzheng01/open-weather-mcp -->

English | [简体中文](https://github.com/kirkzheng01/open-weather-mcp/blob/main/README.zh-CN.md)

[Changelog](https://github.com/kirkzheng01/open-weather-mcp/blob/main/CHANGELOG.md) · [v0.2.1 release notes](https://github.com/kirkzheng01/open-weather-mcp/blob/main/docs/releases/v0.2.1.md)

Open-source weather data MCP server for AI agents — current conditions,
forecasts, historical climate data, and hourly weather in the variables a
building energy model actually consumes.

Useful for any agent that needs weather: HVAC sizing, load estimation,
solar analysis, or just "do I need a jacket".

- **Typical year downloads** via Climate.OneBuilding and PVGIS, with ERA5 fallback.
- **Open-Meteo data**: [Open-Meteo](https://open-meteo.com) — no key required for the rate-limited, non-commercial API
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
| `download_tmy_epw` | Preferred TMY download by location. Nearest OneBuilding station, then PVGIS, then synthetic ERA5 |
| `export_tmy_epw_weather` | A **TMY-style** typical-year EPW: most typical month of each calendar month selected from a multi-year ERA5 record (simplified Sandia-style Finkelstein–Schafer ranking, not TMY3) |
| `get_climate_projection` | Downscaled CMIP6 daily data (1950–2050) for future-climate analysis |

`get_simulation_weather` is the energy-simulation workhorse: give it a site
and a date range and it returns the hourly series an EnergyPlus/OpenStudio
model needs, plus degree-days at your chosen base temperatures for quick
HVAC sanity checks.

`export_epw_weather` goes one step further and writes the industry-standard
**EPW** file itself — 8 header lines + 35-field hourly rows — from explicit Open-Meteo `models=era5`
requests for historical years, so an agent can hand simulation
software a weather file for a site that has no TMY station nearby.
(Actual-year data, not a TMY typical year; fields Open-Meteo lacks use
EPW missing-value codes.)

### Typical-year downloads

Call `download_tmy_epw` with a filename and either a location or coordinates.

```json
{"location":"上海","output_path":"shanghai.epw","source":"auto"}
```

1. **onebuilding** searches the [Climate.OneBuilding regional TMYx catalogs](https://climate.onebuilding.org/sources/)
   for the nearest station within 100 km by great-circle distance. At equal
   distance the latest dated period wins. Check station elevation and local
   terrain before using a nearby station as a proxy.
2. **pvgis** requests an EPW at the coordinates from the
   [European Commission JRC PVGIS 5.3 API](https://joint-research-centre.ec.europa.eu/photovoltaic-geographical-information-system-pvgis/getting-started-pvgis/api-non-interactive-service_en)
   when no qualifying station is nearby.
3. **era5** generates a clearly labelled synthetic grid year from the last
   ten complete years when PVGIS reports no coverage. This uses the
   Open-Meteo terms below. Use `export_tmy_epw_weather` to set custom years.

Specify one of these source names to disable fallback. Network failures,
rate limits and invalid files stop the request. Retry later or select a
source explicitly. The result identifies the source, URL, requested coordinates,
fallback reasons and, for station files, the distance, station ID and period.
Coordinates are shared with PVGIS if queried. Place names use Open-Meteo
geocoding. These services require no API key.

Only the requested EPW is saved. Provider files retain their original bytes
and credits. No station catalogs or weather files ship with this project.
[OneBuilding](https://climate.onebuilding.org/) reserves rights. We found no
explicit permission for redistribution. Check with the provider before
redistributing. See also the [European Commission reuse notice](https://commission.europa.eu/legal-notice_en)
and any third-party data terms. The project MIT license applies to code.
Use a prescribed weather file for compliance.

### Synthetic ERA5 fallback

`export_tmy_epw_weather` builds the typical year instead: from a
multi-year ERA5 record (default the last ten complete years) it selects
the most typical occurrence of each calendar month using a simplified
Sandia-style Finkelstein–Schafer ranking over daily dry-bulb, dew-point,
wind and global-solar indices — the original Sandia weights, with
global solar carrying half the weight — and concatenates them into one
8760-hour EPW. This is not TMY3: TMY3 splits the solar weight between
global and direct-normal radiation (5/20 each), ranks the five
lowest-scoring candidates against the long-term mean and median,
applies persistence checks, and smooths month boundaries; none of
those steps is implemented here, so do not label the output TMY3.
The source year chosen
for each month is reported in the result and recorded in the file
header. It is ERA5 grid-cell data, not a station TMY, so prefer a
prescribed compliance weather file where your jurisdiction has one.

## Hourly simulation and archive timestamps

Hourly history and both simulation modes use ISO 8601 hour starts in local
standard time (00:00–23:00). Both detail modes report `time_basis` and
`utc_offset_seconds`. The offset is fixed for the requested start year.
ERA5 TMY uses the final record year's standard offset across all source years.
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

Both ERA5 export tools require consecutive hourly timestamps and aligned source columns.
An empty or entirely missing column, an invalid measurement or a gap stops the
export before writing. Individual nulls use EPW missing codes. Check
`quality.status` and `quality.missing_values` for coverage of the exported rows.
TMY candidates require complete days for all four scoring variables throughout
the month and at least two eligible years per month. Source years must share
the same site metadata and standard offset.

Horizontal infrared is estimated with the Clark & Allen (1978) clear-sky
emissivity from the dew point, multiplied by the cloud correction
EnergyPlus applies for opaque sky cover in tenths
(`1 + 0.0224N − 0.0035N² + 0.00028N³`, emissivity capped at 1).
Open-Meteo reports total cloud cover, not opaque cover, so total cover
rounded to tenths is used as a proxy for `N` and written to both EPW
sky-cover fields. If dry-bulb, dew point or cloud cover is missing, the
infrared field is the EPW missing code `9999` rather than a clear-sky
assumption.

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

For all three EPW tools, pass a filename such as `"output_path": "berlin-2024.epw"`.
Absolute paths and subdirectories are no longer accepted. The server returns the
saved path. **MCP requires `output_path` for all TMY exports and actual-year
exports longer than 31 days.** Shorter ranges (including 31 days) can omit
it for inline text. The server rejects longer inline requests before
geocoding or archive access. Direct Python calls still support full inline EPW.

MCP tool result text is limited to 256 KiB of UTF-8, including JSON formatting
inside the text. Oversized results return a tool error without partial data.
Use `detail: "summary"`, request fewer days or save EPW to a file.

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

Install with `python -m pip install epw-weather-mcp` and configure your stdio
client to run `open-weather-mcp`. Starting with 0.2.1, `epw-weather-mcp` runs
the same server. Once 0.2.1 is on PyPI, run it with `uvx epw-weather-mcp@0.2.1`.

For 0.2.0, specify the executable explicitly:

```bash
uvx --from epw-weather-mcp==0.2.0 open-weather-mcp
```

To install directly from GitHub or a checkout, use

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

- [`examples/epw-quickstart.md`](https://github.com/kirkzheng01/open-weather-mcp/blob/main/examples/epw-quickstart.md) — generate an
  EPW for any site and load it in EnergyPlus / OpenStudio / DesignBuilder,
  including actual-year vs. TMY guidance.
- [`examples/export_epw.py`](https://github.com/kirkzheng01/open-weather-mcp/blob/main/examples/export_epw.py) — the same export as a
  plain script, no MCP client needed.
- [`examples/export_tmy.py`](https://github.com/kirkzheng01/open-weather-mcp/blob/main/examples/export_tmy.py) — TMY typical-year
  EPW as a plain script, printing the source year chosen for each month.

## Development

```bash
python3 -m pytest tests/
```

### EnergyPlus integration

Set `ENERGYPLUS_EXE` to the full path of an extracted
[EnergyPlus 25.2.0](https://github.com/NatLabRockies/EnergyPlus/releases/tag/v25.2.0)
executable and run `python3 -m pytest -q tests/test_energyplus.py`.
Without this variable the three cases skip. Ubuntu CI with Python 3.12
downloads the official Linux archive and verifies its SHA-256.

The tests use synthetic archive responses without API calls. Both exporters
write EPWs in temporary directories. A weather-only EnergyPlus run checks
every hour of a common year, a leap year and a typical year, including
February 29, hour 24, dry-bulb temperature and horizontal infrared.
These checks cover file ingestion only, leaving building loads and the
representativeness of the selected weather outside their scope.

## License

The [MIT license](https://github.com/kirkzheng01/open-weather-mcp/blob/main/LICENSE) covers this project's code. Keep its copyright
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
further changes. Each tool returns an `attribution` string. Both ERA5 exports
also carry it in `COMMENTS 2`. Summaries aggregate values, EPW conversion
changes units and timestamps, and TMY files combine selected months.

- Historical data and EPW files use [ECMWF ERA5](https://doi.org/10.24381/cds.adbb2d47).
  Generated using Copernicus Climate Change Service information.
- Place searches use [GeoNames](https://www.geonames.org/) via
  [Open-Meteo Geocoding](https://open-meteo.com/en/docs/geocoding-api).
- Credit [CMIP6](https://pcmdi.llnl.gov/CMIP6/TermsOfUse) and
  [Open-Meteo](https://open-meteo.com/en/docs/climate-api) for projections.
  Use the returned `models` field to identify and cite the models used.
