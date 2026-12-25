# Changelog

## 0.2.0 (unreleased)

### Upgrade notes

- MCP tool text is limited to 256 KiB. Set `output_path` for all TMY exports
  and actual-year EPWs longer than 31 days. Direct Python calls are unchanged.
- All three EPW tools accept a single `.epw` filename in `output_path`. Set
  `OPEN_WEATHER_MCP_EXPORT_DIR` on the server to change the default
  `~/weather` directory. Replacing an existing file requires `overwrite: true`.
- All tools validate arguments before making weather requests.
  Supply either a location or a coordinate pair. Supply both dates for
  historical simulation. An incomplete date range now returns an error.
- MCP clients must complete `initialize` and send `notifications/initialized`
  before listing or calling tools. Windows installs include `tzdata`.

### Weather data and exports

- Add `download_tmy_epw` for on-demand OneBuilding station files with PVGIS
  and synthetic ERA5 coverage fallbacks. No weather data is bundled.
- Add an optional EnergyPlus integration test for actual-year and typical-year EPW exports.
- Support Chinese city queries and preserve Chinese characters in example EPW filenames.
- Tool results include source and license credits in `attribution`. ERA5 exports
  include them in `COMMENTS 2`. Downloaded files retain provider headers.
  Climate projections identify `models`.
- Historical requests explicitly select ERA5. Actual-year EPW exports
  preserve February 29 and mark leap days in the header. A complete leap
  year has 8,784 hours. TMY exports retain 8,760 hours.
- ERA5 exports check hourly continuity, array lengths and observation bounds.
  Missing inputs produce EPW missing codes and coverage counts. TMY
  candidates require complete daily scoring indices.
- Historical hourly and simulation results report ISO hour starts and a
  fixed local standard offset. EPW uses hours 1–24 at interval ends.
  Midnight precipitation and radiation belong to the preceding hour.
- Wind direction uses a circular mean. Simulation forecasts request
  missing endpoints for 16-day ranges and report remaining gaps.
- ERA5 horizontal infrared now includes the Clark & Allen cloud-cover
  correction (total cloud cover rounded to tenths as a proxy for opaque
  sky cover, emissivity capped at 1); missing cloud cover yields the
  `9999` missing code instead of a clear-sky estimate. TMY wording now
  states plainly that selection is a simplified Sandia-style ranking,
  not TMY3 (no direct-normal index, persistence check or boundary
  smoothing).
- ERA5 EPW metadata records the annual offset policy. ERA5 TMY applies the final
  record year's offset throughout. Casablanca and El Aaiun use consistent
  annual offsets across different representations of Ramadan clock changes.

### Reliability

- File exports use atomic publication. Set the export directory variable to
  an empty string to disable disk writes while retaining inline results.
- The stdio server negotiates protocol versions, recovers from malformed
  messages and handles ping during tool execution. TMY exposes progress
  and tool cancellation is cooperative.
- Transient Open-Meteo GET failures receive one retry. Upstream error
  reasons and rate-limit guidance are reported when available.
- CI runs Python 3.10 and 3.12 on Ubuntu and Windows.
