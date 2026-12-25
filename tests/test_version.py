"""Check the public version surfaces even when running from a source tree."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from open_weather_mcp import __version__, client, server


def test_version_matches_changelog_and_clients():
    changelog = Path(__file__).resolve().parents[1] / "CHANGELOG.md"
    assert f"## {__version__} " in changelog.read_text(encoding="utf-8")
    assert client.USER_AGENT.split()[0] == f"open-weather-mcp/{__version__}"
    response = server.Session().handle({
        "jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {"protocolVersion": server.PROTOCOL_VERSION, "capabilities": {},
                   "clientInfo": {"name": "version-check", "version": "1"}},
    })
    assert response["result"]["serverInfo"]["version"] == __version__


def test_pypi_readme_has_one_registry_identity_and_portable_links():
    import re

    readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
    assert readme.count("mcp-name:") == 1
    assert "<!-- mcp-name: io.github.kirkzheng01/open-weather-mcp -->" in readme.splitlines()
    # PyPI does not resolve repository-relative Markdown links.
    for target in re.findall(r"\]\(([^)]+)\)", readme):
        assert target.startswith(("https://", "#", "mailto:")), target


def test_pypi_distribution_and_cli_are_distinct():
    import re

    root = Path(__file__).resolve().parents[1]
    config = (root / "pyproject.toml").read_text(encoding="utf-8")
    assert re.search(r'(?m)^name = "epw-weather-mcp"$', config)
    for command in ("open-weather-mcp", "epw-weather-mcp"):
        assert f'{command} = "open_weather_mcp.server:main"' in config.splitlines()
    for filename in ("README.md", "README.zh-CN.md"):
        readme = (root / filename).read_text(encoding="utf-8")
        assert "pip install epw-weather-mcp" in readme
        assert f"uvx epw-weather-mcp@{__version__}" in readme


def test_registry_matches_package_version_and_pypi_ownership():
    import json

    root = Path(__file__).resolve().parents[1]
    manifest = json.loads((root / "server.json").read_text(encoding="utf-8"))
    assert manifest["version"] == __version__
    assert manifest["name"] == "io.github.kirkzheng01/open-weather-mcp"
    marker = f'<!-- mcp-name: {manifest["name"]} -->'
    assert marker in (root / "README.md").read_text(encoding="utf-8").splitlines()
    package, = manifest["packages"]
    assert package["registryType"] == "pypi"
    assert package["identifier"] == "epw-weather-mcp"
    assert package["version"] == __version__
    assert package["transport"]["type"] == "stdio"


def test_current_release_notes_are_linked():
    root = Path(__file__).resolve().parents[1]
    notes = f"docs/releases/v{__version__}.md"
    assert (root / notes).is_file()
    for filename in ("README.md", "README.zh-CN.md"):
        assert notes in (root / filename).read_text(encoding="utf-8")
