#!/usr/bin/env python3
"""Export a TMY typical-year EPW weather file without an MCP client.

Usage:
    PYTHONPATH=src python3 examples/export_tmy.py "San Jose, California"
    PYTHONPATH=src python3 examples/export_tmy.py "Phoenix, AZ" 2011 2020
    PYTHONPATH=src python3 examples/export_tmy.py "Shanghai" 2011 2020 shanghai-tmy.epw

The default record covers the last ten complete years of ERA5 grid data.
Simplified weighted Finkelstein-Schafer scoring selects the lowest-scoring
candidate for each calendar month. The 8760-hour EPW joins the months
without persistence screening or boundary smoothing. Each source year
appears in the console output and file header.

Use the prescribed file for compliance. For a specific historical year,
see examples/export_epw.py.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from open_weather_mcp.exports import location_slug  # noqa: E402
from open_weather_mcp.tools import export_tmy_epw_weather  # noqa: E402


def main(argv: list[str]) -> int:
    if len(argv) not in (2, 4, 5):
        print(__doc__)
        return 2
    location = argv[1]
    args: dict = {"location": location}
    if len(argv) >= 4:
        args["start_year"], args["end_year"] = int(argv[2]), int(argv[3])
    if len(argv) == 5:
        output = argv[4]
    else:
        output = f"{location_slug(location)}-tmy.epw"
    args["output_path"] = output
    result = export_tmy_epw_weather(args)
    print(f"Wrote {result['output_path']} ({result['hourly_rows']} hours, "
          f"reference year {result['reference_year']})")
    months = ", ".join(
        f"{entry['month']:02d}:{entry['source_year']}"
        for entry in result["selected_months"]
    )
    print(f"Source year by month (Jan-Dec): {months}")
    print(result["note"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
