"""Offline TMY provider contract and explicit fallback cases."""
import io
import sys
import zipfile
from datetime import date, timedelta
from pathlib import Path
from urllib.error import HTTPError

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from open_weather_mcp import client, stations, tools


def index(*sites):
    points = []
    for lon, period in sites:
        url = f"{stations.SITE}WMO_Region_2_Asia/test_TMYx{period}.zip"
        points.append(f"""<Placemark><name>Site</name>
        <description><![CDATA[<td>URL {url}</td>]]></description>
        <Point><coordinates>{lon},31,0</coordinates></Point></Placemark>""")
    return ('<kml xmlns="http://earth.google.com/kml/2.1">' + "".join(points) + "</kml>").encode()


@pytest.fixture(scope="module")
def epw():
    lines = ["LOCATION,Site,,CHN,Test,583670,31,121,8,3", "DESIGN CONDITIONS,0",
             "TYPICAL/EXTREME PERIODS,0", "GROUND TEMPERATURES,0",
             "HOLIDAYS/DAYLIGHT SAVINGS,No,0,0,0", "COMMENTS 1,original",
             "COMMENTS 2,credit", "DATA PERIODS,1,1,Data,Sunday,1/1,12/31"]
    for i in range(365):
        day = date(2023, 1, 1) + timedelta(days=i)
        for hour in range(1, 25):
            lines.append(f"2023,{day.month},{day.day},{hour},30,flags" + ",0" * 29)
    return ("\r\n".join(lines) + "\r\n").encode()


def zipped(**entries):
    blob = io.BytesIO()
    with zipfile.ZipFile(blob, "w") as archive:
        for name, data in entries.items():
            archive.writestr(name, data)
    return blob.getvalue()


@pytest.fixture
def args(tmp_path, monkeypatch):
    monkeypatch.setenv("OPEN_WEATHER_MCP_EXPORT_DIR", str(tmp_path))
    return {"latitude": 31, "longitude": 121, "output_path": "site.epw"}


def test_nearest_latest_preserves_bytes_and_credits(monkeypatch, tmp_path, epw, args):
    def get(url, limit):
        if url.endswith(".kml"):
            return index((121.3, ".2012-2026"), (121, ".2004-2018"), (121, ""), (121, ".2011-2025"))
        assert url.endswith("TMYx.2011-2025.zip")
        return zipped(**{"site.EPW": epw, "site.ddy": b"unused"})

    monkeypatch.setattr(stations, "_download", get)
    monkeypatch.setattr(client, "geocode", lambda *a, **kw: {"results": [
        {"name": "上海", "latitude": 31, "longitude": 121}]})
    result = tools.download_tmy_epw({"location": "上海", "output_path": "site.epw"})
    assert result["source"] == "onebuilding" and result["distance_km"] == 0
    assert result["station_id"] == "583670" and result["fallback_reasons"] == []
    assert "GeoNames" in result["attribution"]
    assert (tmp_path / "site.epw").read_bytes() == epw
    assert len(list(tmp_path.iterdir())) == 1
    with pytest.raises(ValueError, match="already exists"):
        tools.download_tmy_epw(args)


def test_station_too_far_uses_pvgis(monkeypatch, args, epw):
    def get(url, limit):
        if url.endswith(".kml"):
            return index((123, ""))
        assert url.startswith(stations.PVGIS + "?lat=31.0&lon=121.0&outputformat=epw")
        return epw

    monkeypatch.setattr(stations, "_download", get)
    result = tools.download_tmy_epw(args)
    assert result["source"] == "pvgis" and "100 km" in result["fallback_reasons"][0]


def test_explicit_source_disables_fallback(args, monkeypatch):
    monkeypatch.setattr(stations, "_download", lambda *a: index((124, "")))
    with pytest.raises(stations.NoCoverage):
        tools.download_tmy_epw({**args, "source": "onebuilding"})


@pytest.mark.parametrize("choice", ["auto", "era5"])
def test_era5_is_labeled_and_last(monkeypatch, args, choice):
    calls = []

    def unavailable(lat, lon, source):
        calls.append(source)
        raise stations.NoCoverage(source)

    monkeypatch.setattr(stations, "download", unavailable)
    monkeypatch.setattr(tools, "_assemble_tmy", lambda *a: {"model": "era5"})
    result = tools.download_tmy_epw({**args, "source": choice})
    assert calls == (["onebuilding", "pvgis"] if choice == "auto" else [])
    assert result["fallback_reasons"] == calls
    assert result["source"] == "era5" and "Synthetic" in result["source_type"]


def test_pvgis_coverage_vs_outage(monkeypatch):
    class Offline:
        def open(self, request, timeout):
            raise HTTPError(request.full_url, status, "error", {}, io.BytesIO(
                b'{"message":"Location outside database coverage"}'))

    monkeypatch.setattr(stations, "build_opener", lambda *_: Offline())
    status = 400
    with pytest.raises(stations.NoCoverage):
        stations.download(31, 121, "pvgis")
    status = 429
    with pytest.raises(ValueError, match="429"):
        stations.download(31, 121, "pvgis")


def test_maintenance_does_not_replace_file(monkeypatch, tmp_path, args):
    target = tmp_path / "site.epw"
    target.write_bytes(b"original")
    monkeypatch.setattr(stations, "_download", lambda *a: b"<html>maintenance</html>")
    with pytest.raises(ValueError, match="annual"):
        tools.download_tmy_epw({**args, "source": "pvgis", "overwrite": True})
    assert target.read_bytes() == b"original"


@pytest.mark.parametrize("overrides", [{"output_path": "../file.epw"}, {"source": "other"},
                                       {"longitude": 181}, {"overwrite": 1}])
def test_preflight_before_network(args, overrides, monkeypatch):
    monkeypatch.setattr(stations, "_download", lambda *_: pytest.fail("unexpected download"))
    with pytest.raises(ValueError):
        tools.download_tmy_epw({**args, **overrides})


def test_bad_calendar_or_mismatched_coordinates(epw):
    with pytest.raises(ValueError, match="calendar"):
        stations._validate_epw(epw.replace(b"2023,1,1,1,", b"2023,1,1,2,", 1), 31, 121)
    with pytest.raises(ValueError, match="location"):
        stations._validate_epw(epw, 30, 121)


def test_malformed_or_ambiguous_archives(monkeypatch):
    for raw in (b"no zip", zipped(**{"a.epw": b"x", "b.epw": b"y"})):
        with pytest.raises(ValueError):
            stations._unzip(raw)
    monkeypatch.setattr(stations, "MAX_EPW", 1)
    with pytest.raises(ValueError):
        stations._unzip(zipped(**{"a.epw": b"xx"}))


def test_invalid_index_does_not_trigger_fallback(monkeypatch):
    raw = index((121, "")).replace(stations.SITE.encode(), b"https://example.org/")
    monkeypatch.setattr(stations, "_download", lambda *a: raw)
    with pytest.raises(ValueError, match="index"):
        stations.nearest(31, 121)


def test_antimeridian():
    assert stations.distance(0, 179.9, 0, -179.9) == pytest.approx(22.24, abs=0.01)
    assert "Region5_Southwest_Pacific" in stations._regions(-15, -179.9)
