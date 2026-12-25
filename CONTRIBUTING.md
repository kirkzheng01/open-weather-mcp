# Contributing

Thanks for helping improve open-weather-mcp.

## Development

Use Python 3.10+ with system IANA time zone data or install `tzdata`. Run the server directly:

```bash
PYTHONPATH=src python3 -m open_weather_mcp
```

Run tests with `python3 -m pytest tests/` (tests mock the network where
possible. For live checks, follow the [Open-Meteo terms](https://open-meteo.com/en/terms)
for the rate-limited, non-commercial free API).

## Guidelines

- Use the standard library for runtime code. Windows needs the `tzdata` database.
- Every tool accepts a place name (`location`) or coordinates
  (`latitude` + `longitude`).
- Simulation-facing tools return SI units; human-facing tools may offer
  `units: "imperial"`.
- New tools need a test and a README table row.

## Pull requests

Small, focused PRs are easiest to review. Describe what changed and how
you verified it (test output or a live tool call).

## Preparing a release

Keep the changelog unreleased until the owner approves a release. Build from
a clean checkout of the reviewed commit. Use a fresh output directory to
avoid mixing versions.

```bash
python -m pytest -q
python -m build --outdir dist
python -m twine check --strict dist/*
```

Install the wheel and source distribution separately in clean environments.
From outside the checkout, run the installed `open-weather-mcp` command,
initialize the session and check `tools/list`. Check that both distributions
contain the MIT license and the README ownership marker in their long
descriptions. Exclude credentials, weather data and station catalogs.

Building does not authorize tagging or publishing. After owner approval and
publication, verify the package version, hashes and description on production
PyPI before submitting any [MCP Registry metadata](https://modelcontextprotocol.io/registry/package-types#pypi-packages).
Use GitHub authentication for `io.github.kirkzheng01/open-weather-mcp` and
match that name exactly to the published `mcp-name:` marker. The registry
is in preview. Recheck its requirements before the first submission.
