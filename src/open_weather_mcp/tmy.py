"""Typical Meteorological Year (TMY) month selection.

This simplified weighted Finkelstein-Schafer (FS) procedure assembles
12 ERA5 grid-cell months into an 8760-hour year. For each daily index
we compare the candidate empirical CDF with the pooled empirical CDF
for that calendar month. The FS score averages absolute differences
at the pooled sample values, counting repeated values. The project
uses these weights out of 24:

===========================  ======
daily index                  weight
===========================  ======
dry-bulb max / min / mean    1/1/2
dew-point max / min / mean   1/1/2
wind-speed max / mean        2/2
global horizontal solar      12
===========================  ======

The candidate with the lowest weighted score wins the month. Each scoring
index must cover every day of a candidate month.

The earliest year wins exact ties. Selection omits persistence screening
and month-boundary smoothing. Use the prescribed file for compliance.
"""
from __future__ import annotations

import bisect
import calendar
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any

from .epw import epw_day_hour

TMY_METHOD = (
    "Simplified weighted Finkelstein-Schafer selection. "
    "No persistence screening or month-boundary smoothing."
)

# (hourly variable, daily aggregation) -> project weight (of 24 total).
INDEX_WEIGHTS: dict[tuple[str, str], float] = {
    ("temperature_2m", "max"): 1.0,
    ("temperature_2m", "min"): 1.0,
    ("temperature_2m", "mean"): 2.0,
    ("dew_point_2m", "max"): 1.0,
    ("dew_point_2m", "min"): 1.0,
    ("dew_point_2m", "mean"): 2.0,
    ("wind_speed_10m", "max"): 2.0,
    ("wind_speed_10m", "mean"): 2.0,
    ("shortwave_radiation", "total"): 12.0,
}

# Days in each month of a non-leap year; February 29 is always dropped so
# the assembled year has exactly 8760 hours.
MONTH_DAYS = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]


def _parse(stamp: str) -> datetime:
    return datetime.fromisoformat(stamp)


def _month_rows(hourly: dict[str, list]) -> dict[tuple[int, int], list[int]]:
    """Row indices grouped by EPW (year, month), Feb 29 excluded.

    Timestamps are end-of-interval labels, so a month runs from the
    1st 01:00 to the next month's 1st 00:00 (its last day, hour 24);
    grouping by EPW date gives exactly that boundary.
    """
    groups: dict[tuple[int, int], list[int]] = defaultdict(list)
    for i, stamp in enumerate(hourly.get("time") or []):
        day, _hour = epw_day_hour(_parse(stamp))
        if day.month == 2 and day.day == 29:
            continue
        groups[(day.year, day.month)].append(i)
    for rows in groups.values():
        rows.sort(key=lambda i: hourly["time"][i])
    return groups


def _complete_months(hourly: dict[str, list]) -> dict[tuple[int, int], list[int]]:
    """Only months with every hour present can be TMY candidates."""
    return {
        key: rows
        for key, rows in _month_rows(hourly).items()
        if len(rows) == MONTH_DAYS[key[1] - 1] * 24
        and all(_parse(hourly["time"][i]) == datetime(*key, 1) + timedelta(hours=h)
                for h, i in enumerate(rows, 1))
    }


def _daily_indices(
    hourly: dict[str, list], rows: list[int]
) -> dict[tuple[str, str], list[float]]:
    """Daily index values for one candidate month.

    A day contributes to an index only when all 24 hourly values are
    present, so a partially missing day cannot skew a daily max/total.
    """
    by_day: dict[int, list[int]] = defaultdict(list)
    for i in rows:
        day, _hour = epw_day_hour(_parse(hourly["time"][i]))
        by_day[day.day].append(i)

    indices: dict[tuple[str, str], list[float]] = defaultdict(list)
    for day in sorted(by_day):
        day_rows = by_day[day]
        if len(day_rows) != 24:
            continue
        for variable, aggregation in INDEX_WEIGHTS:
            series = hourly.get(variable) or []
            values = [series[i] for i in day_rows if i < len(series)]
            if len(values) != 24 or any(v is None for v in values):
                continue
            numbers = [float(v) for v in values]
            if aggregation == "max":
                indices[(variable, aggregation)].append(max(numbers))
            elif aggregation == "min":
                indices[(variable, aggregation)].append(min(numbers))
            elif aggregation == "mean":
                indices[(variable, aggregation)].append(sum(numbers) / len(numbers))
            else:  # total: hourly mean W/m2 summed over the day = Wh/m2
                indices[(variable, aggregation)].append(sum(numbers))
    return indices


def _fs_statistic(candidate: list[float], long_term: list[float]) -> float:
    """Finkelstein-Schafer statistic between two samples of daily values."""
    cand = sorted(candidate)
    pool = sorted(long_term)
    total = 0.0
    for value in pool:
        cdf_pool = bisect.bisect_right(pool, value) / len(pool)
        cdf_cand = bisect.bisect_right(cand, value) / len(cand)
        total += abs(cdf_pool - cdf_cand)
    return total / len(pool)


def select_typical_months(hourly: dict[str, list]) -> list[dict[str, Any]]:
    """Pick the most typical occurrence of each calendar month.

    ``hourly`` is an Open-Meteo-style dict of parallel lists spanning at
    least two complete years. Returns one entry per month (January
    first): ``{"month": 1, "source_year": 2018, "fs_score": 0.031}``,
    where a lower score means a more typical month.
    """
    months = _complete_months(hourly)
    daily = {key: _daily_indices(hourly, rows) for key, rows in months.items()}

    selected: list[dict[str, Any]] = []
    for month in range(1, 13):
        candidates = sorted(
            year for (year, m), indices in daily.items()
            if m == month and all(len(indices.get(index, ())) == MONTH_DAYS[m - 1]
                                  for index in INDEX_WEIGHTS)
        )
        if len(candidates) < 2:
            raise ValueError(
                f"TMY selection needs at least two complete occurrences of "
                f"month {month}; found {len(candidates)}. Widen the year range."
            )
        weight_total = sum(INDEX_WEIGHTS.values())
        scored: list[tuple[float, int]] = []
        for year in candidates:
            score = 0.0
            for index in INDEX_WEIGHTS:
                long_term = [
                    value
                    for other in candidates
                    for value in daily[(other, month)][index]
                ]
                score += INDEX_WEIGHTS[index] * _fs_statistic(
                    daily[(year, month)][index], long_term
                )
            scored.append((score / weight_total, year))
        # Lowest score wins; earliest year breaks an exact tie so the
        # result is deterministic.
        best_score, best_year = min(scored)
        selected.append({
            "month": month,
            "source_year": best_year,
            "fs_score": round(best_score, 4),
            "candidate_years": candidates,
        })
    return selected


def assemble_typical_year(
    hourly: dict[str, list],
    selected: list[dict[str, Any]],
    reference_year: int,
) -> dict[str, list]:
    """Concatenate the selected months into one 8760-hour typical year.

    Row timestamps are rewritten to ``reference_year`` (which must not be
    a leap year) so the result is a single consecutive year a simulator
    run period can target; the true source year of each month stays in
    ``selected`` and in the EPW header comments.
    """
    if calendar.isleap(reference_year):
        raise ValueError(
            f"reference_year {reference_year} is a leap year; a TMY year has "
            "8760 hours, so pick a non-leap reference year."
        )
    months = _complete_months(hourly)
    by_month = {entry["month"]: entry["source_year"] for entry in selected}
    if sorted(by_month) != list(range(1, 13)):
        raise ValueError("selected must contain exactly one entry per month 1-12.")

    assembled: dict[str, list] = {name: [] for name in hourly}
    for month in range(1, 13):
        rows = months.get((by_month[month], month))
        if rows is None:
            raise ValueError(
                f"Selected month {month} from {by_month[month]} is not a "
                "complete month in the hourly data."
            )
        for i in rows:
            day, hour = epw_day_hour(_parse(hourly["time"][i]))
            # End-of-interval label in the reference year; Dec 31 hour 24
            # lands on Jan 1 00:00 of reference_year + 1.
            label = datetime(reference_year, month, day.day) + timedelta(hours=hour)
            for name, series in hourly.items():
                if name == "time":
                    assembled[name].append(label.isoformat(timespec="minutes"))
                else:
                    assembled[name].append(series[i] if i < len(series) else None)
    return assembled
