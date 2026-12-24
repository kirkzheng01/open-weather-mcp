# EPW quickstart: from a place name to an EnergyPlus run

`export_epw_weather` turns any location into an EPW weather file — the
hourly format EnergyPlus, OpenStudio, DesignBuilder and IES-VE load —
using ERA5 reanalysis from Open-Meteo. The included keyless API is
[rate-limited and for non-commercial use](https://open-meteo.com/en/terms).
Keep the credits in the EPW header when sharing the file.

## 1. Generate the file

Through your MCP client, ask the agent:

> Export an EPW file for San Jose, California for 2025 to
> `san-jose-2025.epw`.

Pass only the filename. The default directory is `~/weather` on the server.
See [export settings](../README.md#epw-export-settings) to change or disable it.

Or without an MCP client, from a clone of this repo:

```bash
PYTHONPATH=src python3 examples/export_epw.py "San Jose, California" 2025 san-jose-2025.epw
# Wrote .../weather/san-jose-2025.epw (8760 hours)
```

A common year has 8760 hourly rows and a leap year has 8784, plus the 8 EPW header lines.
The leap flag follows the presence of February 29 in the exported EPW dates. You can
also request a shorter `start_date`/`end_date` range (e.g. a design
week) — the `DATA PERIODS` header then covers just that range.

## 2. Load it in your simulator

- **EnergyPlus (CLI):** `energyplus -w ~/weather/san-jose-2025.epw model.idf`
  (add `-d out/` for the output directory). The run period in your IDF
  must fall inside the EPW's data period.
- **OpenStudio:** Site tab → Weather File → browse to the `.epw`. If
  OpenStudio asks for a `.ddy` design-day file, this export does not
  create one — keep your existing design days, or size from the
  `get_simulation_weather` extremes for the same year.
- **DesignBuilder / IES-VE:** import the `.epw` as a custom weather
  file in the location/weather settings; both accept the standard
  35-field EPW rows this tool writes.

## 3. Actual year vs. TMY — read this before sizing equipment

This is **actual-year** data: the weather that really happened in the
year you picked, including its heat waves and cold snaps. That makes it
the right choice for:

- calibrating a model against a metered year,
- checking how a design would have performed in a specific extreme year,
- sites with no TMY station nearby.

For typical annual energy, `export_tmy_epw_weather` uses simplified
weighted Finkelstein–Schafer scoring on ERA5 grid data (defaulting to the
last ten complete years). The lowest score for each calendar month wins.
The 8,760-hour EPW records the source years. Selection skips persistence
screening and joins months without smoothing. For compliance, use the
weather file your jurisdiction prescribes.

## 4. What's inside (and what isn't)

Populated from ERA5: dry-bulb, dew point, relative humidity, station
pressure, global/direct-normal/diffuse solar, wind direction and speed,
total sky cover, liquid precipitation depth. Horizontal infrared is
estimated from dry-bulb and dew-point temperatures using Clark and Allen
clear-sky emissivity without cloud correction. Cloudy hours may therefore
have too little downward infrared radiation. If either input is missing,
field 13 is 9999. Fields
Open-Meteo does not provide — illuminance, ceiling height, snow,
aerosol optical depth — carry the standard EPW missing-value codes. Hours are labelled 1–24 as the end of the
interval, per the EPW spec.
