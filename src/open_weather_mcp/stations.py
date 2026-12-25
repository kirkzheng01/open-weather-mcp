"""On-demand Climate.OneBuilding TMYx station lookup and PVGIS coordinate TMY."""
from __future__ import annotations

import io
import json
import math
import re
import xml.etree.ElementTree as ET
import zipfile
import zlib
from dataclasses import dataclass
from datetime import date, timedelta
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.parse import quote, urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

from . import client, operation

SITE = "https://climate.onebuilding.org/"
PVGIS = "https://re.jrc.ec.europa.eu/api/v5_3/tmy"
MAX_EPW = 5 * 1024 * 1024
MAX_KM = 100


class NoCoverage(ValueError):
    """Only absence of coverage permits an automatic provider change."""


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def _download(url: str, limit: int) -> bytes:
    operation.checkpoint()
    request = Request(url, headers={"User-Agent": client.USER_AGENT})
    try:
        with build_opener(_NoRedirect).open(request, timeout=30) as response:
            data = response.read(limit + 1)
    except HTTPError as exc:
        with exc:
            if url.startswith(PVGIS + "?") and exc.code == 400:
                try:
                    error = json.loads(exc.read(4096))
                except ValueError:
                    error = {}
                message = str(error.get("message", "")) if isinstance(error, dict) else ""
                if re.search(r"outside.*(coverage|database|area)|over (the )?sea|no (solar )?data available", message, re.I):
                    raise NoCoverage("PVGIS has no coverage at these coordinates.") from exc
        raise ValueError(f"{request.host} returned HTTP {exc.code}. Retry later or select a source.") from exc
    except (OSError, HTTPException) as exc:
        raise ValueError(f"Download failed from {request.host}. Retry later.") from exc
    operation.checkpoint()
    if len(data) > limit:
        raise ValueError(f"Oversized download from {request.host}.")
    return data


def distance(lat: float, lon: float, other_lat: float, other_lon: float) -> float:
    a, b = map(math.radians, (lat, other_lat))
    h = (math.sin((b - a) / 2) ** 2
         + math.cos(a) * math.cos(b) * math.sin(math.radians(other_lon - lon) / 2) ** 2)
    return 12742 * math.asin(math.sqrt(min(1, h)))


@dataclass(frozen=True)
class Station:
    name: str
    lat: float
    lon: float
    url: str
    period: str


# Regional TMYx KML filenames come from https://climate.onebuilding.org/sources/
# Coarse envelopes prune distant catalogs. West > east crosses the date line.
REGIONS = {
    "Region1_Africa": (-51, 39, -27, 79),
    "Region2_Asia": (-9, 56, 35, 156),
    "Region2_Region6_Russia": (40, 83, 17, -167),
    "Region3_South_America": (-65, 15, -111, -25),
    "Region4_USA": (23, 73, 168, -64),
    "Region4_Canada": (40, 85, -143, -50),
    "Region4_NA_CA_Caribbean": (6, 49, -120, 9),
    "Region5_Southwest_Pacific": (-56, 38, 88, -119),
    "Region6_Europe": (25, 85, -75, 47),
    "Region7_Antarctica": (-90, -51, -180, 180),
}


def _regions(lat: float, lon: float):
    # A spherical search cap extends further in longitude near the poles.
    angle = MAX_KM / 6371
    dy = math.degrees(angle)
    dx = 180 if abs(lat) + dy >= 90 else math.degrees(
        math.asin(math.sin(angle) / math.cos(math.radians(lat))))
    for region, (south, north, west, east) in REGIONS.items():
        if south - dy <= lat <= north + dy:
            if east < west:
                east += 360
            if any(west - dx <= x <= east + dx for x in (lon - 360, lon, lon + 360)):
                yield region


def _stations(raw: bytes):
    if b"<!DOCTYPE" in raw.upper():
        raise ValueError("Unexpected station index format.")
    try:
        for _, node in ET.iterparse(io.BytesIO(raw)):
            if not node.tag.endswith("}Placemark") and node.tag != "Placemark":
                continue
            desc = node.findtext("{*}description") or ""
            coords = node.findtext("{*}Point/{*}coordinates") or ""
            name = node.findtext("{*}name") or ""
            node.clear()
            match = re.search(r"URL https://climate\.onebuilding\.org/"
                              r"(WMO_Region_[^<>?#\\]+?_TMYx(?:\.(\d{4}-\d{4}))?\.zip)<", desc)
            if not match or ".." in match[1].split("/"):
                continue
            lon, lat, *_ = map(float, coords.split(","))
            if -90 <= lat <= 90 and -180 <= lon <= 180 and (lon or lat):
                yield Station(name, lat, lon, SITE + quote(match[1], safe="/%"), match[2] or "")
    except (ET.ParseError, ValueError) as exc:
        raise ValueError("Invalid OneBuilding station index.") from exc


def nearest(lat: float, lon: float) -> Station:
    best = None
    for region in _regions(lat, lon):
        url = f"{SITE}sources/{region}_TMYx_EPW_Processing_locations.kml"
        raw = _download(url, 40 * 1024 * 1024)
        count = 0
        for station in _stations(raw):
            count += 1
            if count % 512 == 0:
                operation.checkpoint()
            km = distance(lat, lon, station.lat, station.lon)
            if km <= MAX_KM:
                # For the same site prefer the most recent dated TMYx.
                rank = (km, -int(station.period[-4:] or 0), station.url)
                if best is None or rank < best[0]:
                    best = (rank, station)
        if not count:
            raise ValueError("OneBuilding returned an empty or unrecognized station index.")
    if best is None:
        raise NoCoverage(f"No OneBuilding TMYx station within {MAX_KM} km.")
    return best[1]


def _unzip(raw: bytes) -> bytes:
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            entries = [e for e in archive.infolist() if e.filename.lower().endswith(".epw")]
            if len(entries) != 1 or entries[0].file_size > MAX_EPW:
                raise ValueError("Expected one size-limited EPW in the station archive.")
            # Never extract paths or write companion files.
            with archive.open(entries[0]) as stream:
                return stream.read(MAX_EPW + 1)
    except (zipfile.BadZipFile, zlib.error, RuntimeError, EOFError) as exc:
        raise ValueError("Invalid OneBuilding ZIP.") from exc


def _validate_epw(raw: bytes, lat: float, lon: float) -> list[str]:
    lines = raw.splitlines()
    if len(raw) > MAX_EPW or len(lines) != 8768 or not lines[7].startswith(b"DATA PERIODS,"):
        raise ValueError("Expected an annual TMY EPW with 8760 hours.")
    location = lines[0].decode("utf-8-sig", errors="replace").split(",")
    if len(location) < 10 or location[0] != "LOCATION":
        raise ValueError("Missing EPW LOCATION header.")
    y, x = map(float, location[6:8])
    if not (-90 <= y <= 90 and -180 <= x <= 180) or distance(lat, lon, y, x) > 5:
        raise ValueError("EPW location differs from the requested site by more than 5 km.")
    for day in range(365):
        stamp = date(2001, 1, 1) + timedelta(days=day)
        for hour in range(1, 25):
            fields = lines[7 + day * 24 + hour].split(b",")
            if len(fields) != 35 or list(map(int, fields[1:4])) != [stamp.month, stamp.day, hour]:
                raise ValueError("Invalid EPW hourly record or calendar.")
    return location


def download(lat: float, lon: float, source: str) -> tuple[bytes, dict]:
    if source == "onebuilding":
        station = nearest(lat, lon)
        url = station.url
        raw = _unzip(_download(url, 10 * 1024 * 1024))
        location = _validate_epw(raw, station.lat, station.lon)
        info = {"station": station.name, "station_id": location[5],
                "distance_km": round(distance(lat, lon, station.lat, station.lon), 2),
                "period": station.period or "full record",
                "attribution": "Climate.OneBuilding TMYx https://climate.onebuilding.org/"}
    else:
        url = PVGIS + "?" + urlencode({"lat": lat, "lon": lon, "outputformat": "epw"})
        raw = _download(url, MAX_EPW)
        location = _validate_epw(raw, lat, lon)
        info = {"attribution": "European Commission Joint Research Centre PVGIS https://re.jrc.ec.europa.eu/"}
    return raw, {**info, "source": source, "source_url": url,
                 "latitude": float(location[6]), "longitude": float(location[7]),
                 "hourly_rows": 8760, "bytes": len(raw)}
