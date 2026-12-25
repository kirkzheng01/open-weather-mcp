"""Publish completed EPW files in a server-controlled directory."""
from __future__ import annotations

import ntpath
import os
import re
import tempfile
from pathlib import Path, PureWindowsPath
from typing import Any

from . import operation


def location_slug(location: str) -> str:
    """Keep Unicode letters and digits in auto-generated example filenames."""
    return re.sub(r"[\W_]+", "-", location.lower()).strip("-") or "weather"


def _reserved(name: str) -> bool:
    if hasattr(ntpath, "isreserved"):
        return ntpath.isreserved(name)
    return PureWindowsPath(name).is_reserved()


def export_target(args: dict[str, Any]) -> Path | None:
    """Validate the destination before network access. Create nothing yet."""
    name = args.get("output_path")
    if name is None:
        if "overwrite" in args:
            raise ValueError("overwrite requires output_path.")
        return None
    if (not isinstance(name, str) or not name or name != name.strip()
            or name.startswith(".") or any(c in '<>:"/\\|?*' or ord(c) < 32 for c in name)
            or _reserved(name) or Path(name).suffix.lower() != ".epw"):
        raise ValueError("output_path must be a single .epw filename without directories.")
    configured = os.environ.get("OPEN_WEATHER_MCP_EXPORT_DIR", "~/weather")
    if not configured.strip():
        raise ValueError("File export is disabled. Check OPEN_WEATHER_MCP_EXPORT_DIR.")
    root = Path(configured).expanduser()
    if not root.is_absolute() or root.is_symlink() or root.resolve() != root:
        raise ValueError("OPEN_WEATHER_MCP_EXPORT_DIR must be an absolute, non-symlink directory.")
    if root.exists() and not root.is_dir():
        raise ValueError("The configured export directory is not a directory.")
    target = root / name
    if target.is_symlink() or (target.exists() and not target.is_file()):
        raise ValueError("Export destination must be a regular file.")
    if target.exists() and not args.get("overwrite"):
        raise ValueError("File already exists. Choose a new name or explicitly set overwrite=true.")
    return target


def finish_export(result: dict[str, Any], epw: str | bytes, target: Path | None,
                  *, overwrite: bool) -> dict[str, Any]:
    operation.checkpoint()
    if target is None:
        return {**result, "epw_text": epw}

    root = target.parent
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if root.is_symlink() or root.resolve() != root:
        raise ValueError("Export directory changed during the request.")
    # Stage on the same filesystem. link() atomically refuses a competing
    # destination even if it appeared after preflight. Never truncate in place.
    tmp = tempfile.NamedTemporaryFile(dir=root, delete=False)
    try:
        with tmp:
            tmp.write(epw if isinstance(epw, bytes) else epw.encode("utf-8"))
        operation.checkpoint()
        if overwrite:
            os.replace(tmp.name, target)
        else:
            os.link(tmp.name, target)
    finally:
        Path(tmp.name).unlink(missing_ok=True)
    return {**result, "output_path": str(target)}
