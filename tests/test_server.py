import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from open_weather_mcp import tools  # noqa: E402
from open_weather_mcp.server import Session  # noqa: E402


def initialized_session():
    handle = Session().handle
    init = handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": "2025-11-25", "capabilities": {},
        "clientInfo": {"name": "pytest", "version": "1"}}})
    assert init["result"]["serverInfo"]["name"] == "open-weather-mcp"
    assert "download_tmy_epw" in init["result"]["instructions"]
    assert "do not use web search or shell downloads" in init["result"]["instructions"]
    assert handle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    return handle


def test_initialize_and_tools_list():
    handle = initialized_session()
    listed = handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    names = [t["name"] for t in listed["result"]["tools"]]
    assert names == [
        "geocode_location", "get_current_weather", "get_forecast",
        "get_historical_weather", "get_simulation_weather", "export_epw_weather",
        "export_tmy_epw_weather", "get_climate_projection", "download_tmy_epw",
    ]


def test_unknown_tool_is_error():
    handle = initialized_session()
    resp = handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                   "params": {"name": "nope", "arguments": {}}})
    assert resp["error"]["code"] == -32602


def test_simulation_weather_degree_days(monkeypatch):
    fake = {
        "latitude": 37.33, "longitude": -121.89, "timezone": "America/Los_Angeles",
        "elevation": 26.0, "hourly_units": {"temperature_2m": "°C"},
        "hourly": {"time": [f"2026-01-01T{h:02d}:00" for h in range(24)], "temperature_2m": [8.0] * 24},
    }
    monkeypatch.setattr(tools.client, "archive", lambda *a, **k: fake)
    out = tools.get_simulation_weather({
        "latitude": 37.33, "longitude": -121.89,
        "start_date": "2026-01-01", "end_date": "2026-01-01",
    })
    # 24 h at 8 °C, heating base 18 °C -> exactly 10 heating degree-days.
    assert out["degree_days"]["heating_degree_days"] == 10.0
    assert out["degree_days"]["cooling_degree_days"] == 0.0
    json.dumps(out)  # must stay JSON-serializable for MCP transport
