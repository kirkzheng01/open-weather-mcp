"""MCP tool definitions and handlers.

Every tool accepts either a place name (``location``) or coordinates
(``latitude`` + ``longitude``), so an AI agent can ask in plain language
("weather in San Jose") or with exact site coordinates for simulation work.
"""
from __future__ import annotations

import calendar
import math
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.error import HTTPError

from . import client, operation, stations
from .epw import build_epw
from .exports import export_target, finish_export
from .validation import validate
from .observations import BOUNDS, check_columns, quality_report, validate_values, validate_window
from .timezones import hourly_to_local_standard, offset_policy
from .tmy import assemble_typical_year, select_typical_months

LOCATION_PROPS = {
    "location": {"type": "string", "description": "Use a place name instead of coordinates, e.g. 'San Jose, California' or '上海'. Geocoded automatically."},
    "latitude": {"type": "number", "minimum": -90, "maximum": 90, "description": "Latitude in decimal degrees. Supply both coordinates instead of location."},
    "longitude": {"type": "number", "minimum": -180, "maximum": 180, "description": "Longitude in decimal degrees."},
}

# Variables a building-energy model (EnergyPlus / OpenStudio) actually needs.
SIMULATION_HOURLY = [
    "temperature_2m", "relative_humidity_2m", "dew_point_2m",
    "wind_speed_10m", "wind_direction_10m", "surface_pressure",
    "shortwave_radiation", "direct_radiation", "diffuse_radiation",
    "direct_normal_irradiance", "terrestrial_radiation",
    "precipitation", "cloud_cover",
]


DETAIL_PROP = {
    "type": "string", "enum": ["summary", "full"],
    "description": "Output size (default 'summary'): compact aggregates that "
                   "keep agent token cost low. Use 'full' for the full hourly/"
                   "daily series. MCP result text is limited to 256 KiB.",
}

# Variables whose mean is meaningless (codes / flags): min/max only.
_CODE_VARS = ("weather_code", "is_day")


def _detail(args: dict[str, Any]) -> str:
    detail = args.get("detail", "summary")
    if detail not in ("summary", "full"):
        raise ValueError(f"detail must be 'summary' or 'full', got {detail!r}.")
    return detail


def _wind_mean(values: list[float]) -> float | None:
    """Equally weighted circular mean, undefined for cancelling directions."""
    x = math.fsum(math.cos(math.radians(v)) for v in values)
    y = math.fsum(math.sin(math.radians(v)) for v in values)
    if math.hypot(x, y) <= 1e-12 * len(values):
        return None
    return round(math.degrees(math.atan2(y, x)), 2) % 360


def _aggregate(series: dict[str, Any], key_len: int) -> list[dict[str, Any]]:
    """Collapse a time series into per-period min/max/mean rows.

    ``key_len`` 10 groups hourly rows by day (YYYY-MM-DD), 7 groups daily
    rows by month (YYYY-MM). Precipitation also gets a period sum, since
    a mean hourly rate hides the total an agent usually wants.
    """
    times = series.get("time") or []
    variables = [k for k in series if k != "time"]
    counts: Counter[str] = Counter()
    periods: dict[str, dict[str, list[float]]] = {}
    for i, stamp in enumerate(times):
        period = str(stamp)[:key_len]
        counts[period] += 1
        bucket = periods.setdefault(period, {})
        for var in variables:
            values = series.get(var) or []
            value = values[i] if i < len(values) else None
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                bucket.setdefault(var, []).append(float(value))
    rows: list[dict[str, Any]] = []
    for period in sorted(periods):
        row: dict[str, Any] = {"period": period}
        for var in variables:
            values = periods[period].get(var)
            if not values:
                row[var] = {"missing": counts[period]}
                continue
            stats: dict[str, Any] = {"min": min(values), "max": max(values)}
            if len(values) < counts[period]:
                stats["missing"] = counts[period] - len(values)
            if var == "wind_direction_10m":
                stats["mean"] = _wind_mean(values)
            elif var not in _CODE_VARS:
                stats["mean"] = round(sum(values) / len(values), 2)
            if var in ("precipitation", "precipitation_sum"):
                stats["sum"] = round(sum(values), 2)
            row[var] = stats
        rows.append(row)
    return rows


def _loc(args: dict[str, Any]) -> tuple[float, float, str | None]:
    return client.resolve_location(args.get("location"), args.get("latitude"), args.get("longitude"))


def _archive_window(
    lat: float, lon: float, start: str, end: str, *, epw: bool, offset_year: int | None = None,
) -> tuple[dict[str, Any], dict[str, list], float, datetime, datetime]:
    """Fetch padded archive data and the requested local-standard midnight bounds."""
    start_day = date.fromisoformat(start)
    end_day = date.fromisoformat(end)
    if end_day < start_day:
        raise ValueError("end_date must be on or after start_date.")
    # Padding must stay within the ERA5 archive.
    archive_start = date(1940, 1, 1)
    if start_day < archive_start:
        raise ValueError("ERA5 coverage starts on 1940-01-01.")
    fetch_start = max(start_day - timedelta(days=2), archive_start)
    # Avoid asking for future padding when checking recent ERA5 availability.
    today = datetime.now(timezone.utc).date()
    fetch_end = max(end_day, min(end_day + timedelta(days=2), today))
    data = client.archive(
        lat, lon,
        fetch_start.isoformat(), fetch_end.isoformat(),
        hourly=",".join(BOUNDS if epw else SIMULATION_HOURLY), timezone="auto", timeformat="unixtime",
    )
    raw = data.get("hourly") or {}
    if epw:
        check_columns(raw)
    elif any(isinstance(t, (int, float)) and t % 60 for t in raw.get("time", [])):
        raise ValueError("Off-minute archive timestamp.")
    hourly, offset = hourly_to_local_standard(
        raw, data.get("timezone"), offset_year or start_day.year,
    )
    window_start = datetime(start_day.year, start_day.month, start_day.day)
    window_end = datetime(end_day.year, end_day.month, end_day.day) + timedelta(days=1)
    return data, hourly, offset, window_start, window_end


def _archive_local_standard(
    lat: float, lon: float, start: str, end: str, *, offset_year: int | None = None,
) -> tuple[dict[str, Any], dict[str, list], float]:
    """EPW uses end labels, from 01:00 through the following midnight."""
    data, hourly, offset, window_start, window_end = _archive_window(
        lat, lon, start, end, epw=True, offset_year=offset_year)
    keep = [
        i for i, stamp in enumerate(hourly.get("time") or [])
        if window_start < datetime.fromisoformat(stamp) <= window_end
    ]
    filtered = {
        name: [hourly[name][i] for i in keep]
        for name in ("time", *BOUNDS)
    }
    validate_window(filtered, window_start, window_end)
    return data, filtered, offset


# Open-Meteo labels these measurements by the end of the preceding hour.
_INTERVAL_VARS = {
    "precipitation", "shortwave_radiation", "direct_radiation", "diffuse_radiation",
    "direct_normal_irradiance", "terrestrial_radiation",
}


def _archive_hours(lat: float, lon: float, start: str, end: str) -> dict[str, Any]:
    """Align both kinds of measurement to local hour starts before grouping."""
    data, hourly, offset, begin, stop = _archive_window(lat, lon, start, end, epw=False)
    return _align_hours(data, hourly, offset, begin, stop)


def _simulation_forecast(lat: float, lon: float, days: int, past: int) -> dict[str, Any]:
    """Use the provider's first civil date to anchor the local forecast window."""
    data = client.forecast(
        lat, lon, hourly=",".join(SIMULATION_HOURLY), timeformat="unixtime",
        forecast_days=min(days + 1, 16), past_days=past, timezone="auto",
    )
    raw = data.get("hourly") or {}
    times = raw.get("time") or []
    if not times:
        raise ValueError("No hourly forecast records.")
    # The API starts at local midnight. Its offset identifies the calendar
    # date only. Standard time comes from the zone database.
    first = datetime.fromtimestamp(times[0] + data["utc_offset_seconds"], tz=timezone.utc)
    begin = datetime(first.year, first.month, first.day)
    stop = begin + timedelta(days=days + past)
    hourly, offset = hourly_to_local_standard(raw, data.get("timezone"), begin.year)
    if days == 16:
        # The day-based API cannot supply the last interval's end timestamp.
        # Ask for only the missing tail, retaining the original forecast.
        end_epoch = int(stop.replace(tzinfo=timezone.utc).timestamp() - offset * 3600)
        if times[-1] < end_epoch:
            raw = _extend_forecast(lat, lon, data, end_epoch)
            hourly, offset = hourly_to_local_standard(raw, data["timezone"], begin.year)
    return _align_hours(data, hourly, offset, begin, stop)


def _extend_forecast(lat: float, lon: float, data: dict, end_epoch: int) -> dict:
    """Fetch missing endpoint samples without moving values across gaps."""
    raw = data["hourly"]
    last = raw["time"][-1]
    # UTC avoids the local-date limit east of Greenwich. Fractional zones
    # need their native grid because the provider rounds UTC hours down.
    shift = data["utc_offset_seconds"] if last % 3600 else 0
    zone = data["timezone"] if shift else "GMT"

    def label(epoch: int) -> str:
        return datetime.fromtimestamp(epoch + shift, timezone.utc).strftime("%Y-%m-%dT%H:%M")

    params = {"hourly": ",".join(SIMULATION_HOURLY), "timeformat": "unixtime", "timezone": zone}
    try:
        try:
            extra = client.forecast(lat, lon, **params, start_hour=label(last + 3600),
                                    end_hour=label(end_epoch))
        except client.OpenMeteoError as exc:
            # A fractional zone's next local date can exceed the explicit
            # date limit. The rolling horizon preserves its minute grid.
            if not shift or not isinstance(exc.__cause__, HTTPError) or exc.__cause__.code != 400:
                raise
            extra = client.forecast(lat, lon, **params, forecast_hours=384)
    except client.OpenMeteoError:
        # Preserve the initial forecast and report missing hours to the caller.
        return raw
    extra = extra.get("hourly") or {}
    if any(len(column) != len(raw["time"]) for column in raw.values()):
        raise ValueError("Misaligned hourly forecast columns.")
    keep = [i for i, t in enumerate(extra.get("time", [])) if last < t <= end_epoch]
    extended = {}
    for key, values in raw.items():
        tail = extra.get(key) or []
        extended[key] = values + [tail[i] if i < len(tail) else None for i in keep]
    return extended


def _align_hours(data: dict, hourly: dict, offset: float, begin: datetime, stop: datetime) -> dict:
    hours = (stop - begin).days * 24
    # One extra slot supplies the last preceding-hour measurement. Index by
    # timestamp so a gap never shifts later measurements into an earlier hour.
    indices: list[int | None] = [None] * (hours + 1)
    times = hourly.get("time") or []
    for i, stamp in enumerate(times):
        moment = datetime.fromisoformat(stamp)
        if begin <= moment <= stop:
            slot = (moment - begin) // timedelta(hours=1)
            if moment.minute or moment.second or moment.microsecond or indices[slot] is not None:
                raise ValueError(f"Duplicate or off-hour weather timestamp: {stamp}")
            indices[slot] = i
    if not any(i is not None for i in indices):
        raise ValueError("No hourly weather records in the requested date range.")
    aligned: dict[str, list] = {"time": [(begin + timedelta(hours=h)).isoformat(timespec="minutes")
                        for h in range(hours)]}
    for name, values in hourly.items():
        if name == "time":
            continue
        if not isinstance(values, list) or len(values) != len(times):
            raise ValueError(f"Expected {len(times)} hourly values for {name}.")
        slots = indices[1:] if name in _INTERVAL_VARS else indices[:-1]
        aligned[name] = [values[i] if i is not None else None for i in slots]
    return {
        **data, "hourly": aligned,
        "hourly_units": {**(data.get("hourly_units") or {}), "time": "iso8601"},
        "utc_offset_seconds": int(offset * 3600),
        "time_basis": "local standard time (no DST), hour start",
    }


# These notices also travel in EPW COMMENTS 2. Keep them on one line
# without commas and never interpolate location names or other user input.
_API_CREDIT = "Open-Meteo https://open-meteo.com/ (CC BY 4.0 https://creativecommons.org/licenses/by/4.0/)"
_PLACE_CREDIT = "Location data from GeoNames https://www.geonames.org/"
_ERA5_CREDIT = "ERA5 (ECMWF). Generated using Copernicus Climate Change Service information."


def _credit(source: str, name: str | None) -> str:
    credit = f"Adapted by open-weather-mcp from {_API_CREDIT}. {source}".rstrip()
    return f"{credit} {_PLACE_CREDIT}" if name else credit


def _with_place(data: dict[str, Any], name: str | None) -> dict[str, Any]:
    source = ""
    if data.get("model") == client.ARCHIVE_MODEL:
        source = _ERA5_CREDIT
    elif "models" in data:
        source = "CMIP6 https://open-meteo.com/en/docs/climate-api"
    data["attribution"] = _credit(source, name)
    if name:
        data = {"resolved_location": name, **data}
    return data


def geocode_location(args: dict[str, Any]) -> dict[str, Any]:
    validate(args, SCHEMAS["geocode_location"])
    data = client.geocode(args["name"], count=int(args.get("count", 5)), language=args.get("language"))
    return {**data, "attribution": f"{_PLACE_CREDIT} via {_API_CREDIT}"}


def _unit_params(args: dict[str, Any]) -> dict[str, str]:
    """Map units=imperial to Open-Meteo's unit parameters (default metric)."""
    if args.get("units") == "imperial":
        return {"temperature_unit": "fahrenheit", "wind_speed_unit": "mph",
                "precipitation_unit": "inch"}
    return {}


def get_current_weather(args: dict[str, Any]) -> dict[str, Any]:
    validate(args, SCHEMAS["get_current_weather"])
    lat, lon, name = _loc(args)
    data = client.forecast(
        lat, lon,
        current="temperature_2m,relative_humidity_2m,apparent_temperature,is_day,precipitation,weather_code,cloud_cover,pressure_msl,wind_speed_10m,wind_direction_10m,wind_gusts_10m",
        timezone="auto",
        **_unit_params(args),
    )
    return _with_place({k: data.get(k) for k in ("latitude", "longitude", "timezone", "current_units", "current")}, name)


def get_forecast(args: dict[str, Any]) -> dict[str, Any]:
    validate(args, SCHEMAS["get_forecast"])
    lat, lon, name = _loc(args)
    days = args.get("days", 7)
    detail = _detail(args)
    params: dict[str, Any] = {
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,sunrise,sunset,precipitation_sum,wind_speed_10m_max,shortwave_radiation_sum",
        "forecast_days": days,
        "timezone": "auto",
        **_unit_params(args),
    }
    if detail == "full":
        params["hourly"] = ("temperature_2m,relative_humidity_2m,precipitation_probability,"
                            "precipitation,weather_code,wind_speed_10m,shortwave_radiation")
    data = client.forecast(lat, lon, **params)
    if detail == "summary":
        return _with_place({
            "detail": "summary",
            **{k: data.get(k) for k in ("latitude", "longitude", "timezone", "daily_units", "daily")},
            "note": "Daily summary only; pass detail='full' for the hourly series.",
        }, name)
    return _with_place({k: data.get(k) for k in ("latitude", "longitude", "timezone", "hourly_units", "hourly", "daily_units", "daily")}, name)


def get_historical_weather(args: dict[str, Any]) -> dict[str, Any]:
    validate(args, SCHEMAS["get_historical_weather"])
    lat, lon, name = _loc(args)
    granularity = args.get("granularity", "daily")
    detail = _detail(args)
    if granularity == "hourly":
        data = _archive_hours(lat, lon, args["start_date"], args["end_date"])
    else:
        data = client.archive(
            lat, lon, args["start_date"], args["end_date"], timezone="auto",
            daily="temperature_2m_max,temperature_2m_min,temperature_2m_mean,precipitation_sum,wind_speed_10m_max,shortwave_radiation_sum",
        )
    if detail == "full":
        keys = ("latitude", "longitude", "timezone", "hourly_units", "hourly", "daily_units", "daily",
                "time_basis", "utc_offset_seconds")
        return _with_place({"model": client.ARCHIVE_MODEL, **{k: data[k] for k in keys if k in data}}, name)
    base = {k: data.get(k) for k in ("latitude", "longitude", "timezone")}
    base["model"] = client.ARCHIVE_MODEL
    if granularity == "hourly":
        hourly = data.get("hourly") or {}
        rows = len(hourly.get("time") or [])
        # Beyond ~2 months even per-day rows are token-heavy: go monthly.
        key, label = (7, "monthly_summary") if rows > 62 * 24 else (10, "daily_summary")
        return _with_place({
            "detail": "summary", **base, "hourly_units": data.get("hourly_units"),
            "time_basis": data["time_basis"], "utc_offset_seconds": data["utc_offset_seconds"],
            "hourly_rows": rows,
            label: _aggregate(hourly, key),
            "note": f"Per-{'month' if key == 7 else 'day'} min/max/mean of the hourly series; "
                    "pass detail='full' for hourly rows.",
        }, name)
    daily = data.get("daily") or {}
    if len(daily.get("time") or []) <= 62:
        return _with_place({
            "detail": "summary", **base,
            "daily_units": data.get("daily_units"), "daily": daily,
        }, name)
    return _with_place({
        "detail": "summary", **base, "daily_units": data.get("daily_units"),
        "daily_rows": len(daily.get("time") or []),
        "monthly_summary": _aggregate(daily, 7),
        "note": "Per-month min/max/mean of the daily series; pass detail='full' for raw daily rows.",
    }, name)


def get_simulation_weather(args: dict[str, Any]) -> dict[str, Any]:
    """Hourly weather in the variables an energy model consumes.

    Source is the forecast API for recent/future dates, or the archive
    (ERA5 reanalysis) when start_date/end_date are given.
    """
    validate(args, SCHEMAS["get_simulation_weather"])
    lat, lon, name = _loc(args)
    historical = bool(args.get("start_date") and args.get("end_date"))
    if historical:
        data = _archive_hours(lat, lon, args["start_date"], args["end_date"])
        source = "Open-Meteo archive (ERA5 reanalysis)"
    else:
        days = args.get("days", 7)
        data = _simulation_forecast(lat, lon, days, int(args.get("past_days", 0)))
        source = "Open-Meteo forecast"
    hourly = data.get("hourly") or {}
    # Degree-days from hourly temperature: a quick sanity metric for HVAC sizing.
    if historical:
        span = date.fromisoformat(args["end_date"]) - date.fromisoformat(args["start_date"])
        expected_hours = (span.days + 1) * 24
    else:
        expected_hours = (days + int(args.get("past_days", 0))) * 24
    temperatures = hourly.get("temperature_2m") or []
    if len(temperatures) > len(hourly.get("time") or []):
        raise ValueError("Temperature series exceeds the number of hourly timestamps.")
    validate_values("temperature_2m", hourly.get("time") or [], temperatures)
    temps = [t for t in temperatures if t is not None]
    degree_days = None
    if temps:
        base_h = float(args.get("heating_base_c", 18.0))
        base_c = float(args.get("cooling_base_c", 24.0))
        degree_days = {
            "heating_degree_days": round(sum(max(0.0, base_h - t) for t in temps) / 24, 2),
            "cooling_degree_days": round(sum(max(0.0, t - base_c) for t in temps) / 24, 2),
            "heating_base_c": base_h, "cooling_base_c": base_c,
            "hours": len(temps),
            "temperature_min_c": min(temps), "temperature_max_c": max(temps),
            "temperature_mean_c": round(sum(temps) / len(temps), 2),
        }
    result: dict[str, Any] = {
        "source": source,
        "latitude": data.get("latitude"), "longitude": data.get("longitude"),
        "timezone": data.get("timezone"), "elevation_m": data.get("elevation"),
        "hourly_units": data.get("hourly_units"),
        "degree_days": degree_days,
        "temperature_coverage": {
            "expected_hours": expected_hours, "valid_hours": len(temps),
            "complete": len(temps) == expected_hours,
        },
        "note": "Variables map to EnergyPlus weather inputs (dry-bulb, humidity, wind, solar, pressure). "
                "For a full EPW file, pair this with a typical-year dataset.",
    }
    if not historical:
        missing = {k: values.count(None) for k, values in hourly.items()
                   if k != "time" and None in values}
        if missing:
            result["missing_hours"] = missing
            result["note"] += " Some forecast hours are unavailable. See missing_hours."
    if len(temps) != expected_hours:
        result["note"] += " Incomplete temperature coverage. Degree-days use valid hours only."
    if historical:
        result["model"] = client.ARCHIVE_MODEL
    result["time_basis"] = data["time_basis"]
    result["utc_offset_seconds"] = data["utc_offset_seconds"]
    if _detail(args) == "full":
        result["hourly"] = hourly
    else:
        rows = len(hourly.get("time") or [])
        # Beyond ~2 months even per-day rows are token-heavy: go monthly,
        # so a full-year summary stays a dozen rows, not 365.
        key, label = (7, "monthly_summary") if rows > 62 * 24 else (10, "daily_summary")
        result["detail"] = "summary"
        result["hourly_rows"] = rows
        result[label] = _aggregate(hourly, key)
        result["note"] += (f" Summary mode: per-{'month' if key == 7 else 'day'} "
                           "min/max/mean; pass detail='full' for the "
                           "hourly series, or use export_epw_weather to write "
                           "an EPW file directly.")
    return _with_place(result, name)


def _offset_metadata(zone: str, year: int, offset: float) -> dict[str, Any]:
    return {"timezone": zone, "offset_year": year, "utc_offset_seconds": int(offset * 3600),
            "offset_policy": offset_policy(zone, year)}


def _offset_comment(metadata: dict[str, Any]) -> str:
    return (f"Fixed offset {metadata['utc_offset_seconds']} s for {metadata['timezone']} "
            f"using {metadata['offset_policy']} ({metadata['offset_year']}).")


def export_epw_weather(args: dict[str, Any]) -> dict[str, Any]:
    """Generate an EPW file (EnergyPlus/OpenStudio/DesignBuilder weather).

    Give a full `year` for an actual-year file (8760 or 8784 hours) from ERA5, or a
    start_date/end_date range of at most one year. With `output_path` the
    file is written in the configured export directory and only a summary
    is returned. MCP permits inline text for at most 31 days.
    """
    validate(args, SCHEMAS["export_epw_weather"])
    target = export_target(args)
    lat, lon, name = _loc(args)
    if args.get("year"):
        year = int(args["year"])
        start, end = f"{year}-01-01", f"{year}-12-31"
    else:
        start, end = args["start_date"], args["end_date"]
    data, hourly, offset = _archive_local_standard(lat, lon, start, end)
    city = (name or f"{lat:.2f}_{lon:.2f}").split(",")[0]
    clock = _offset_metadata(data["timezone"], date.fromisoformat(start).year, offset)
    credit = _credit(_ERA5_CREDIT, name)
    epw = build_epw(
        hourly, city=city, latitude=float(data.get("latitude", lat)),
        longitude=float(data.get("longitude", lon)),
        elevation_m=float(data.get("elevation") or 0),
        timezone_offset=offset,
        source="Open-Meteo archive (ERA5 reanalysis)",
        attribution=credit,
        comment="Actual-year ERA5 reanalysis from Open-Meteo. " + _offset_comment(clock),
    )
    rows = len(hourly.get("time") or [])
    result: dict[str, Any] = {
        "model": client.ARCHIVE_MODEL,
        "attribution": credit,
        **clock,
        "quality": quality_report(hourly),
        "format": "EPW (EnergyPlus Weather)",
        "resolved_location": name, "start_date": start, "end_date": end,
        "hourly_rows": rows, "bytes": len(epw.encode("utf-8")),
        "header": epw.splitlines()[:8],
        "note": "Actual-year ERA5 data, not a TMY typical year. "
                "Check quality.missing_values before simulation.",
    }
    return finish_export(result, epw, target, overwrite=args.get("overwrite", False))


def export_tmy_epw_weather(args: dict[str, Any]) -> dict[str, Any]:
    """Generate a TMY (typical meteorological year) EPW file.

    Fetches ERA5 hourly data year by year over start_year..end_year
    (default: the last ten complete years), picks the most typical
    occurrence of each calendar month with a simplified Sandia-style
    Finkelstein-Schafer ranking (original Sandia weights, no TMY3
    persistence or boundary smoothing), and concatenates them into one
    8760-hour EPW labelled with reference_year. The source year chosen
    for each month is returned and recorded in the EPW header.
    """
    validate(args, SCHEMAS["export_tmy_epw_weather"])
    return _assemble_tmy(args, export_target(args))


def _assemble_tmy(args: dict[str, Any], target: Path | None,
                  location: tuple[float, float, str | None] | None = None) -> dict[str, Any]:
    end_year = int(args.get("end_year") or date.today().year - 1)
    start_year = int(args.get("start_year") or end_year - 9)
    if end_year >= date.today().year:
        raise ValueError(
            f"end_year must be a complete year (<= {date.today().year - 1}); "
            "the current year has no typical December yet."
        )
    if start_year < 1940:
        raise ValueError("start_year must be >= 1940 (ERA5 archive start).")
    if not 2 <= end_year - start_year + 1 <= 30:
        raise ValueError(
            "TMY selection needs 2-30 years of record "
            f"(got {start_year}-{end_year}); ten or more is recommended."
        )
    reference_year = int(args.get("reference_year") or end_year)
    while calendar.isleap(reference_year):
        if args.get("reference_year"):
            raise ValueError(
                f"reference_year {reference_year} is a leap year; a TMY year "
                "has 8760 hours, so pick a non-leap reference year."
            )
        reference_year -= 1

    lat, lon, name = location or _loc(args)
    hourly: dict[str, list] = {}
    meta: dict[str, Any] = {}
    offset = 0.0
    total = end_year - start_year + 2  # annual downloads plus assembly
    for year in range(start_year, end_year + 1):
        operation.report(year - start_year, total)
        data, year_hourly, year_offset = _archive_local_standard(
            lat, lon, f"{year}-01-01", f"{year}-12-31", offset_year=end_year)
        if meta and (year_offset != offset or any(
            data.get(k) != meta.get(k) for k in ("latitude", "longitude", "elevation", "timezone")
        )):
            raise ValueError(f"Inconsistent archive site or standard offset in {year}.")
        offset = year_offset
        meta = meta or data
        for variable, series in year_hourly.items():
            hourly.setdefault(variable, []).extend(series or [])

    operation.report(total - 1, total)
    selected = select_typical_months(hourly)
    operation.checkpoint()
    typical = assemble_typical_year(hourly, selected, reference_year)
    city = (name or f"{lat:.2f}_{lon:.2f}").split(",")[0]
    source_years = ",".join(str(entry["source_year"]) for entry in selected)
    clock = _offset_metadata(meta["timezone"], end_year, offset)
    credit = _credit(_ERA5_CREDIT, name)
    epw = build_epw(
        typical, city=city, latitude=float(meta.get("latitude", lat)),
        longitude=float(meta.get("longitude", lon)),
        elevation_m=float(meta.get("elevation") or 0),
        timezone_offset=offset,
        source="Open-Meteo archive (ERA5 reanalysis)",
        attribution=credit,
        comment=(
            f"TMY typical meteorological year generated by open-weather-mcp "
            f"from ERA5 reanalysis {start_year}-{end_year} (simplified "
            f"Sandia-style Finkelstein-Schafer selection, not TMY3). Row year is reference "
            f"year {reference_year}; source years Jan-Dec: {source_years}. {_offset_comment(clock)}"
        ),
    )
    result: dict[str, Any] = {
        "model": client.ARCHIVE_MODEL,
        "attribution": credit,
        "format": "EPW (EnergyPlus Weather), TMY typical year",
        "resolved_location": name,
        "quality": quality_report(typical),
        **clock,
        "record_years": [start_year, end_year],
        "reference_year": reference_year,
        "selected_months": [
            {k: entry[k] for k in ("month", "source_year", "fs_score")}
            for entry in selected
        ],
        "hourly_rows": len(typical.get("time") or []),
        "bytes": len(epw.encode("utf-8")),
        "header": epw.splitlines()[:8],
        "note": "Typical year assembled from the most typical month of each "
                "calendar month in the record (lower fs_score = more typical). "
                "Simplified Sandia-style selection, not TMY3 (no direct-normal "
                "index, persistence check or boundary smoothing). ERA5 grid-cell "
                "data, not a station TMY: use for typical annual "
                "energy where no TMY station exists, not where a jurisdiction "
                "prescribes a specific compliance weather file.",
    }
    result = finish_export(result, epw, target, overwrite=args.get("overwrite", False))
    operation.report(total, total)
    return result


def download_tmy_epw(args: dict[str, Any]) -> dict[str, Any]:
    """Only a coverage miss advances the automatic chain. Preserve provider bytes."""
    validate(args, SCHEMAS["download_tmy_epw"])
    target = export_target(args)
    if target is None:
        raise ValueError("Specify output_path for the downloaded EPW.")
    lat, lon, name = _loc(args)
    requested = args.get("source", "auto")
    sources = ("onebuilding", "pvgis", "era5") if requested == "auto" else (requested,)
    reasons = []
    for source in sources:
        operation.checkpoint()
        if source == "era5":
            result = _assemble_tmy(args, target, (lat, lon, name))
            result.update(source="era5", source_url=client.ARCHIVE_URL,
                          source_type="Synthetic ERA5 grid fallback (simplified Sandia-style)")
        else:
            try:
                raw, info = stations.download(lat, lon, source)
            except stations.NoCoverage as exc:
                if requested != "auto":
                    raise
                reasons.append(str(exc))
                continue
            if name:
                info["attribution"] += f" {_PLACE_CREDIT} via {_API_CREDIT}"
            info["source_type"] = "Station TMYx" if source == "onebuilding" else "PVGIS coordinate TMY"
            info["resolved_location"] = name
            result = finish_export(info, raw, target, overwrite=args.get("overwrite", False))
        return {**result, "requested_latitude": lat, "requested_longitude": lon,
                "fallback_reasons": reasons}
    raise stations.NoCoverage("No TMY source available.")


def get_climate_projection(args: dict[str, Any]) -> dict[str, Any]:
    validate(args, SCHEMAS["get_climate_projection"])
    lat, lon, name = _loc(args)
    models = args.get("models", "EC_Earth3P_HR")
    data = client.climate(
        lat, lon, args["start_date"], args["end_date"], models,
        daily="temperature_2m_max,temperature_2m_min,temperature_2m_mean,precipitation_sum,wind_speed_10m_mean,shortwave_radiation_sum",
        timezone="auto",
    )
    if _detail(args) == "full":
        keys = ("latitude", "longitude", "timezone", "daily_units", "daily")
        return _with_place({"models": models, **{k: data[k] for k in keys if k in data}}, name)
    daily = data.get("daily") or {}
    base = {k: data.get(k) for k in ("latitude", "longitude", "timezone", "daily_units")}
    base["models"] = models
    if len(daily.get("time") or []) <= 62:
        return _with_place({"detail": "summary", **base, "daily": daily}, name)
    return _with_place({
        "detail": "summary", **base,
        "daily_rows": len(daily.get("time") or []),
        "monthly_summary": _aggregate(daily, 7),
        "note": "Per-month min/max/mean of the daily series; pass detail='full' for raw daily rows.",
    }, name)


EXPORT_PROPS = {
    "output_path": {"type": "string", "description": "Single .epw filename in the configured export directory. Required for TMY and actual-year ranges over 31 days."},
    "overwrite": {"type": "boolean", "default": False, "description": "Replace an existing EPW only with explicit user approval."},
}


TOOLS: list[dict[str, Any]] = [
    {
        "name": "geocode_location",
        "description": "Resolve a place name to coordinates (latitude/longitude, country, timezone, population).",
        "inputSchema": {"type": "object", "properties": {
            "name": {"type": "string", "description": "Place name to search for."},
            "count": {"type": "integer", "minimum": 1, "maximum": 100, "description": "Max results (default 5)."},
            "language": {"type": "string", "description": "Search and result language. Defaults to 'zh' for Han characters and 'en' otherwise."},
        }, "required": ["name"]},
        "handler": geocode_location,
    },
    {
        "name": "get_current_weather",
        "description": "Current conditions: temperature, humidity, wind, pressure, precipitation, cloud cover.",
        "inputSchema": {"type": "object", "properties": {**LOCATION_PROPS, "units": {"type": "string", "enum": ["metric", "imperial"], "description": "Unit system (default metric; imperial = °F, mph, inch)."}}},
        "handler": get_current_weather,
    },
    {
        "name": "get_forecast",
        "description": "Forecast for the next 1-16 days, including solar radiation. Daily summary by default; detail='full' adds the hourly series.",
        "inputSchema": {"type": "object", "properties": {
            **LOCATION_PROPS,
            "days": {"type": "integer", "minimum": 1, "maximum": 16, "description": "Forecast days, 1-16 (default 7)."},
            "units": {"type": "string", "enum": ["metric", "imperial"], "description": "Unit system (default metric)."},
            "detail": DETAIL_PROP,
        }},
        "handler": get_forecast,
    },
    {
        "name": "get_historical_weather",
        "description": "Historical weather (ERA5 reanalysis, from 1940) for a date range, daily or hourly. Compact summary by default (per-day aggregates for hourly, per-month for long daily ranges); detail='full' returns raw rows.",
        "inputSchema": {"type": "object", "properties": {
            **LOCATION_PROPS,
            "start_date": {"type": "string", "format": "date", "description": "Start date YYYY-MM-DD."},
            "end_date": {"type": "string", "format": "date", "description": "End date YYYY-MM-DD."},
            "granularity": {"type": "string", "enum": ["daily", "hourly"], "description": "Default 'daily'."},
            "detail": DETAIL_PROP,
        }, "required": ["start_date", "end_date"]},
        "handler": get_historical_weather,
    },
    {
        "name": "get_simulation_weather",
        "description": "Hourly weather in building-energy-simulation variables (dry-bulb temperature, relative humidity, "
                       "dew point, wind speed/direction, surface pressure, global/direct/diffuse solar radiation, "
                       "precipitation, cloud cover) plus heating/cooling degree-days. Use for EnergyPlus/OpenStudio "
                       "workflows, HVAC sizing, and load estimation. Compact per-day summary plus degree-days by "
                       "default; detail='full' returns the hourly series. Give start_date/end_date for historical "
                       "(ERA5) data, or days for a forecast.",
        "inputSchema": {"type": "object", "properties": {
            **LOCATION_PROPS,
            "start_date": {"type": "string", "format": "date", "description": "Historical start YYYY-MM-DD (with end_date)."},
            "end_date": {"type": "string", "format": "date", "description": "Historical end YYYY-MM-DD."},
            "days": {"type": "integer", "minimum": 1, "maximum": 16, "description": "Forecast days 1-16 when no dates given (default 7)."},
            "past_days": {"type": "integer", "minimum": 0, "maximum": 92, "description": "Include this many past days in forecast mode (0-92)."},
            "heating_base_c": {"type": "number", "description": "Heating degree-day base °C (default 18)."},
            "cooling_base_c": {"type": "number", "description": "Cooling degree-day base °C (default 24)."},
            "detail": DETAIL_PROP,
        }},
        "handler": get_simulation_weather,
    },
    {
        "name": "export_epw_weather",
        "description": "Generate an EPW weather file for building energy simulation software "
                       "(EnergyPlus, OpenStudio, DesignBuilder, IES-VE). Give a full year for an "
                       "actual-year EPW (8760 hours, 8784 in leap years) from ERA5 reanalysis, or a range up to one year. Set "
                       "output_path to a .epw filename in the configured export directory. "
                       "Inline output is limited to 31 days and 256 KiB.",
        "inputSchema": {"type": "object", "properties": {
            **LOCATION_PROPS,
            "year": {"type": "integer", "minimum": 1940, "maximum": 9998, "description": "Full historical year, e.g. 2025 (8760 hours)."},
            "start_date": {"type": "string", "format": "date", "description": "Range start YYYY-MM-DD (instead of year)."},
            "end_date": {"type": "string", "format": "date", "description": "Range end YYYY-MM-DD."},
            **EXPORT_PROPS,
        }},
        "handler": export_epw_weather,
    },
    {
        "name": "export_tmy_epw_weather",
        "description": "Synthetic ERA5 fallback. Prefer download_tmy_epw for station files. Generate a TMY EPW for "
                       "building energy simulation (EnergyPlus, OpenStudio, DesignBuilder): "
                       "the most typical occurrence of each calendar month is selected from "
                       "a multi-year ERA5 record with a simplified Sandia-style "
                       "Finkelstein-Schafer ranking (not TMY3: no direct-normal index, "
                       "persistence check or boundary smoothing) "
                       "and concatenated into one 8760-hour year. Use for typical annual "
                       "energy. Requires output_path in the configured export directory.",
        "inputSchema": {"type": "object", "properties": {
            **LOCATION_PROPS,
            "start_year": {"type": "integer", "minimum": 1940, "maximum": 9998, "description": "First record year (default: end_year - 9)."},
            "end_year": {"type": "integer", "minimum": 1940, "maximum": 9998, "description": "Last complete record year (default: last year). Record must span 2-30 years; 10+ recommended."},
            "reference_year": {"type": "integer", "minimum": 1, "maximum": 9998, "description": "Non-leap year labelling the assembled rows (default: latest non-leap year <= end_year)."},
            **EXPORT_PROPS,
        }},
        "handler": export_tmy_epw_weather,
    },
    {
        "name": "get_climate_projection",
        "description": "Downscaled CMIP6 climate-model daily data (1950-2050) for future-climate energy analysis. Per-month summary for long ranges by default; detail='full' returns raw daily rows.",
        "inputSchema": {"type": "object", "properties": {
            **LOCATION_PROPS,
            "start_date": {"type": "string", "format": "date", "description": "Start date YYYY-MM-DD."},
            "end_date": {"type": "string", "format": "date", "description": "End date YYYY-MM-DD."},
            "models": {"type": "string", "description": "Climate model, e.g. EC_Earth3P_HR (default), MPI_ESM1_2_XR, CMCC_CM2_VHR4."},
            "detail": DETAIL_PROP,
        }, "required": ["start_date", "end_date"]},
        "handler": get_climate_projection,
    },
    {
        "name": "download_tmy_epw",
        "description": "Preferred typical-year EPW for a place or coordinates. Download the nearest "
                       "Climate.OneBuilding station within 100 km, then PVGIS for the coordinates "
                       "if too far, then a synthetic ERA5 fallback if PVGIS lacks coverage. "
                       "Returns source, location, fallback reasons and saved path.",
        "inputSchema": {"type": "object", "properties": {
            **LOCATION_PROPS,
            "source": {"type": "string", "enum": ["auto", "onebuilding", "pvgis", "era5"],
                       "default": "auto", "description": "Choose one source to disable automatic fallback."},
            **EXPORT_PROPS,
        }, "required": ["output_path"]},
        "handler": download_tmy_epw,
    },
]

SCHEMAS = {t["name"]: t["inputSchema"] for t in TOOLS}
for schema in SCHEMAS.values():
    schema["additionalProperties"] = False

HANDLERS: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {t["name"]: t["handler"] for t in TOOLS}


def check_inline_export(name: str, args: dict[str, Any]) -> None:
    """Apply MCP-only limits before geocoding or downloading archive data."""
    if "output_path" in args:
        return
    if name == "export_tmy_epw_weather":
        raise ValueError("TMY export over MCP requires output_path. Set it to a .epw filename.")
    if name == "export_epw_weather":
        validate(args, SCHEMAS[name])
        if "year" not in args:
            start, end = (date.fromisoformat(args[k]) for k in ("start_date", "end_date"))
            if (end - start).days + 1 <= 31:
                return
        raise ValueError("Inline MCP EPW is limited to 31 days. Set output_path to a .epw filename.")


def public_tool_list() -> list[dict[str, Any]]:
    listing = [{k: t[k] for k in ("name", "description", "inputSchema")} for t in TOOLS]
    for tool in listing:
        if tool["name"] == "export_tmy_epw_weather":
            tool["inputSchema"] = {**tool["inputSchema"], "required": ["output_path"]}
    return listing
