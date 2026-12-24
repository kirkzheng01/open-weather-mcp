"""Weather observation integrity at the export boundary."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from open_weather_mcp import tools
from open_weather_mcp.epw import build_epw


@pytest.mark.parametrize("dry, dew", [(None, 4), (12, None), (None, None)])
def test_missing_infrared_inputs(dry, dew):
    hourly = {"time": ["2024-01-01T01:00"], "temperature_2m": [dry], "dew_point_2m": [dew]}
    text = build_epw(hourly, city="Test", latitude=0, longitude=0, elevation_m=0,
                     timezone_offset=0, source="test")
    assert text.splitlines()[8].split(",")[12] == "9999"


def test_empty_archive_does_not_write(monkeypatch, tmp_path):
    monkeypatch.setattr(tools.client, "archive", lambda *a, **kw: {"hourly": {}})
    monkeypatch.setenv("OPEN_WEATHER_MCP_EXPORT_DIR", str(tmp_path))
    path = tmp_path / "weather.epw"
    with pytest.raises(ValueError, match="hour"):
        tools.export_epw_weather({"latitude": 0, "longitude": 0, "year": 2023,
                                  "output_path": path.name})
    assert not path.exists()


@pytest.fixture
def day(monkeypatch):
    hourly = {k: [10.0] * 24 for k in tools.SIMULATION_HOURLY}
    hourly["surface_pressure"] = [1013.0] * 24
    hourly["time"] = [f"2023-01-01T{h:02d}:00" for h in range(1, 24)] + ["2023-01-02T00:00"]
    monkeypatch.setattr(tools.client, "archive", lambda *a, **kw: {"timezone": "UTC", "hourly": hourly})
    return hourly


ARGS = {"latitude": 0, "longitude": 0, "start_date": "2023-01-01", "end_date": "2023-01-01"}


@pytest.mark.parametrize("stamp", ["2023-01-01T01:00", "2023-01-01T02:30"])
def test_invalid_interval_even_when_count_matches(day, stamp):
    day["time"][1] = stamp
    with pytest.raises(ValueError, match="timestamp"):
        tools.export_epw_weather(ARGS)


def test_missing_final_hour(day):
    for series in day.values():
        series.pop()
    with pytest.raises(ValueError, match="24 hours"):
        tools.export_epw_weather(ARGS)


@pytest.mark.parametrize("values", [[1] * 23, [None] * 24, [float("nan")] * 24,
                                    [101] * 24, [True] * 24, ["20"] * 24])
def test_bad_column(day, values):
    day["relative_humidity_2m"] = values
    with pytest.raises(ValueError, match="relative_humidity_2m"):
        tools.export_epw_weather(ARGS)


def test_partial_coverage_and_epw_codes(day):
    day["dew_point_2m"][0] = day["precipitation"][0] = None
    result = tools.export_epw_weather(ARGS)
    assert result["quality"]["status"] == "partial"
    assert result["quality"]["missing_values"]["dew_point_2m"] == 1
    rows = result["epw_text"].splitlines()[8:]
    first = rows[0].split(",")
    assert first[7] == "99.9" and first[12] == "9999"
    assert first[-2:] == ["999.0", "99"]
    assert rows[1].split(",")[12] != "9999"


@pytest.mark.parametrize("valid", [0, 12, 24])
def test_temperature_coverage(day, valid):
    day["time"] = [f"2023-01-01T{h:02d}:00" for h in range(24)]
    day["temperature_2m"] = [8] * valid + [None] * (24 - valid)
    result = tools.get_simulation_weather(ARGS)
    assert result["temperature_coverage"] == {
        "expected_hours": 24, "valid_hours": valid, "complete": valid == 24,
    }
    if valid:
        assert result["degree_days"]["heating_degree_days"] == 10 * valid / 24
    else:
        assert result["degree_days"] is None


def test_subminute_epoch_rejected_before_conversion(day):
    day["time"] = [1672531200 + h * 3600 + 1 for h in range(1, 25)]
    with pytest.raises(ValueError, match="timestamp"):
        tools.export_epw_weather(ARGS)


def test_invalid_temperature_cannot_enter_degree_days(day):
    day["temperature_2m"][0] = float("inf")
    with pytest.raises(ValueError, match="temperature_2m"):
        tools.get_simulation_weather(ARGS)


def test_clear_sky_estimate_is_independent_of_cloud_cover():
    hourly = {"time": ["2023-01-01T01:00", "2023-01-01T02:00"],
              "temperature_2m": [20, 20], "dew_point_2m": [10, 10],
              "cloud_cover": [0, 100]}
    text = build_epw(hourly, city="Test", latitude=0, longitude=0, elevation_m=0,
                     timezone_offset=0, source="test")
    lines = text.splitlines()
    assert "Clark and Allen clear-sky" in lines[6]
    assert "without cloud correction" in lines[6]
    rows = [line.split(",") for line in lines[8:]]
    assert [row[22] for row in rows] == ["0", "10"]
    # Clark and Allen at 293.15 K dry bulb and 283.15 K dew point gives
    # 341.23 W/m², reported as 341 Wh/m² for a one-hour interval.
    assert [row[12] for row in rows] == ["341", "341"]


@pytest.mark.parametrize("name", ["export_epw_weather", "export_tmy_epw_weather"])
def test_export_descriptions_disclose_limits(name):
    description = next(tool["description"] for tool in tools.TOOLS if tool["name"] == name)
    assert "clear-sky" in description and "without cloud correction" in description
    if name == "export_tmy_epw_weather":
        assert "Simplified weighted Finkelstein-Schafer" in description
        assert "No persistence screening" in description
