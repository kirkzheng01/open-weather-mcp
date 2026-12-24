import calendar
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from open_weather_mcp import tools  # noqa: E402
from open_weather_mcp.tmy import assemble_typical_year, select_typical_months  # noqa: E402


def synthetic_years(offsets):
    """Hourly data for {year: temperature offset}; offset 0 is most typical.

    Every index shifts with the offset (temperature, dew point, wind and
    solar all move together), so the zero-offset year must win every
    month against a colder/dimmer and a hotter/brighter year.
    """
    hourly = {name: [] for name in (
        "time", "temperature_2m", "dew_point_2m", "relative_humidity_2m",
        "wind_speed_10m", "wind_direction_10m", "surface_pressure",
        "shortwave_radiation", "direct_radiation", "diffuse_radiation",
        "direct_normal_irradiance", "terrestrial_radiation",
        "precipitation", "cloud_cover",
    )}
    for year, offset in sorted(offsets.items()):
        for month in range(1, 13):
            days = calendar.monthrange(year, month)[1]
            for day in range(1, days + 1):
                # End-of-interval labels: EPW hours 1..24 of this day.
                for hour in range(1, 25):
                    temp = 10 + month + (day % 7) + hour / 10 + offset
                    solar = max(0.0, 400 - abs(hour - 12) * 60) * (1 + offset / 20)
                    if hour == 24:
                        stamp = (f"{year + (month == 12)}-{month % 12 + 1:02d}-01T00:00"
                                 if day == days else
                                 f"{year}-{month:02d}-{day + 1:02d}T00:00")
                    else:
                        stamp = f"{year}-{month:02d}-{day:02d}T{hour:02d}:00"
                    hourly["time"].append(stamp)
                    hourly["temperature_2m"].append(temp)
                    hourly["dew_point_2m"].append(temp - 5)
                    hourly["relative_humidity_2m"].append(60)
                    hourly["wind_speed_10m"].append(3 + offset / 5)
                    hourly["wind_direction_10m"].append(180)
                    hourly["surface_pressure"].append(1013.0)
                    hourly["shortwave_radiation"].append(solar)
                    hourly["direct_radiation"].append(solar / 2)
                    hourly["diffuse_radiation"].append(solar / 2)
                    hourly["direct_normal_irradiance"].append(solar)
                    hourly["terrestrial_radiation"].append(300)
                    hourly["precipitation"].append(0.0)
                    hourly["cloud_cover"].append(50)
    return hourly


def test_selects_the_typical_year_for_every_month():
    hourly = synthetic_years({2021: -5.0, 2022: 0.0, 2023: 5.0})
    selected = select_typical_months(hourly)
    assert [entry["month"] for entry in selected] == list(range(1, 13))
    assert all(entry["source_year"] == 2022 for entry in selected)
    assert all(0 <= entry["fs_score"] < 0.5 for entry in selected)


def test_assembled_year_is_8760_hours_in_reference_year():
    hourly = synthetic_years({2021: -5.0, 2022: 0.0, 2023: 5.0})
    selected = select_typical_months(hourly)
    typical = assemble_typical_year(hourly, selected, reference_year=2023)
    assert len(typical["time"]) == 8760
    assert typical["time"][0] == "2023-01-01T01:00"
    assert typical["time"][-1] == "2024-01-01T00:00"  # Dec 31 hour 24
    assert typical["time"] == sorted(typical["time"])


def test_leap_february_source_drops_feb_29():
    hourly = synthetic_years({2023: 0.0, 2024: 0.0})
    selected = [
        {"month": month, "source_year": 2024, "fs_score": 0.0}
        for month in range(1, 13)
    ]
    typical = assemble_typical_year(hourly, selected, reference_year=2023)
    assert len(typical["time"]) == 8760
    # February contributes 28*24 rows; Mar 1 00:00 is Feb 28 hour 24.
    february = [s for s in typical["time"]
                if "2023-02-01T01:00" <= s <= "2023-03-01T00:00"]
    assert len(february) == 28 * 24


def test_leap_reference_year_is_rejected():
    hourly = synthetic_years({2021: -5.0, 2022: 0.0, 2023: 5.0})
    selected = select_typical_months(hourly)
    with pytest.raises(ValueError, match="leap year"):
        assemble_typical_year(hourly, selected, reference_year=2024)


def test_single_year_record_is_rejected():
    with pytest.raises(ValueError, match="at least two"):
        select_typical_months(synthetic_years({2022: 0.0}))


def test_export_tmy_tool_writes_epw(monkeypatch, tmp_path):
    hourly = synthetic_years({2021: -5.0, 2022: 0.0, 2023: 5.0})

    def fake_archive(lat, lon, start, end, **kwargs):
        # Fetch range is widened by 2 days; target year starts start+2d.
        from datetime import date, timedelta

        year = (date.fromisoformat(start) + timedelta(days=2)).year
        rows = [i for i, stamp in enumerate(hourly["time"])
                if f"{year}-01-01T00:00" < stamp <= f"{year + 1}-01-01T00:00"]
        return {
            "latitude": lat, "longitude": lon, "elevation": 26.0,
            "timezone": "America/Los_Angeles", "utc_offset_seconds": -25200,
            "hourly": {name: [series[i] for i in rows]
                       for name, series in hourly.items()},
        }

    monkeypatch.setattr(tools.client, "archive", fake_archive)
    monkeypatch.setenv("OPEN_WEATHER_MCP_EXPORT_DIR", str(tmp_path))
    output = tmp_path / "san-jose-tmy.epw"
    result = tools.export_tmy_epw_weather({
        "latitude": 37.33, "longitude": -121.89,
        "start_year": 2021, "end_year": 2023, "output_path": output.name,
    })
    assert result["hourly_rows"] == 8760
    assert result["model"] == "era5"
    assert result["header"][4].split(",")[1] == "No"
    assert result["reference_year"] == 2023
    assert all(entry["source_year"] == 2022 for entry in result["selected_months"])
    lines = output.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 8 + 8760
    assert "TMY typical meteorological year" in lines[5]
    for summary in (lines[5], result["note"]):
        assert "Simplified weighted Finkelstein-Schafer" in summary
        assert "No persistence screening or month-boundary smoothing" in summary
    assert "clear-sky" in lines[6] and "clear-sky" in result["note"]
    assert "source years Jan-Dec: 2022,2022" in lines[5]
    assert result["attribution"] in lines[6]
    assert "Copernicus" in lines[6] and "CC BY 4.0" in lines[6]
    assert len(lines[8].split(",")) == 35


@pytest.mark.parametrize("defect", ["duplicate", "missing_solar"])
def test_incomplete_month_cannot_win(defect):
    hourly = synthetic_years({2021: 0, 2022: 0, 2023: 0})
    if defect == "duplicate":
        hourly["time"][1] = hourly["time"][0]
    else:
        hourly["shortwave_radiation"][1] = None
    selected = select_typical_months(hourly)
    assert selected[0]["candidate_years"] == [2022, 2023]
    assert selected[1]["candidate_years"] == [2021, 2022, 2023]


@pytest.mark.parametrize("defect", ["missing_column", "offset"])
def test_inconsistent_second_archive_year(monkeypatch, defect):
    years = iter([synthetic_years({2021: 0}), synthetic_years({2022: 0})])

    def archive(*args, **kwargs):
        hourly = next(years)
        second = hourly["time"][0].startswith("2022")
        if second and defect == "missing_column":
            del hourly["cloud_cover"]
        return {"hourly": hourly, "timezone": "Asia/Tokyo" if second and defect == "offset" else "UTC"}

    monkeypatch.setattr(tools.client, "archive", archive)
    with pytest.raises(ValueError, match="cloud_cover|offset"):
        tools.export_tmy_epw_weather({"latitude": 0, "longitude": 0,
                                      "start_year": 2021, "end_year": 2022})


def test_istanbul_tmy_uses_one_offset_across_reform(monkeypatch):
    from datetime import datetime, timedelta, timezone

    years = iter([2016, 2017])

    def archive(*args, **kwargs):
        year = next(years)
        hourly = synthetic_years({year: 0})
        fixed = timezone(timedelta(hours=3))
        hourly["time"] = [int(datetime.fromisoformat(t).replace(tzinfo=fixed).timestamp())
                          for t in hourly["time"]]
        return {"hourly": hourly, "timezone": "Europe/Istanbul"}

    monkeypatch.setattr(tools.client, "archive", archive)
    result = tools.export_tmy_epw_weather({"latitude": 41, "longitude": 29,
                                           "start_year": 2016, "end_year": 2017})
    assert result["hourly_rows"] == 8760
    assert result["offset_policy"] == "iana_monthly_standard_mode"
    assert result["offset_policy"] in result["header"][5]
    assert result["offset_year"] == 2017
    assert result["utc_offset_seconds"] == 10800
    assert result["header"][0].split(",")[8] == "3.0"


def test_documented_daily_index_weights():
    from open_weather_mcp.tmy import INDEX_WEIGHTS

    totals = {}
    for (variable, aggregation), weight in INDEX_WEIGHTS.items():
        totals[variable] = totals.get(variable, 0) + weight
    assert totals == {"temperature_2m": 4, "dew_point_2m": 4,
                      "wind_speed_10m": 4, "shortwave_radiation": 12}
    assert INDEX_WEIGHTS[("shortwave_radiation", "total")] == 12


def test_exact_ties_prefer_earlier_year():
    selected = select_typical_months(synthetic_years({2023: 0.0, 2022: 0.0}))
    assert [entry["source_year"] for entry in selected] == [2022] * 12
