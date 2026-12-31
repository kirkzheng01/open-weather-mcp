"""Line-delimited JSON-RPC over UTF-8 stdio, one MCP session per connection."""
from __future__ import annotations

import json
import os
import sys
import traceback
from concurrent.futures import CancelledError, ThreadPoolExecutor
from threading import Event, Lock
from typing import Any, Callable

from . import __version__, operation
from .client import OpenMeteoError
from .tools import HANDLERS, MAX_RESULT_BYTES, check_inline_export, public_tool_list

PROTOCOL_VERSION = "2025-11-25"
SUPPORTED = (PROTOCOL_VERSION, "2025-06-18", "2024-11-05")
MAX_PENDING = 8
MAX_FRAME_BYTES = 1024 * 1024
Message = dict[str, Any]


def _result(req_id: Any, result: Message) -> Message:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _error(req_id: Any, code: int, message: str) -> Message:
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}


def _result_text(data: Any) -> str:
    # Stop encoding large arrays as soon as the UTF-8 budget is exhausted.
    buf = bytearray()
    for part in json.JSONEncoder(ensure_ascii=False, allow_nan=False).iterencode(data):
        chunk = part.encode("utf-8")
        if len(buf) + len(chunk) > MAX_RESULT_BYTES:
            raise ValueError(
                "Tool result exceeds 256 KiB. Request a shorter range, use summary "
                "detail, reduce count or specify output_path for EPW exports."
            )
        buf.extend(chunk)
    return buf.decode("utf-8")


def _diagnose(context: str) -> None:
    print(context, file=sys.stderr)
    traceback.print_exc(file=sys.stderr)


def _call(req_id: Any, name: str, args: Message) -> Message:
    operation.checkpoint()
    try:
        if os.getenv("OPEN_WEATHER_MCP_DEBUG") == "1":
            print(f"Calling tool {name}", file=sys.stderr)
        check_inline_export(name, args)
        data = HANDLERS[name](args)
        text = _result_text(data)
        failed = False
    except CancelledError:
        raise
    except (ValueError, OpenMeteoError) as exc:
        text, failed = f"Error: {exc}", True
    except OSError:
        text, failed = "Error: Could not publish the EPW. Check the export directory and filename.", True
    except Exception:
        _diagnose(f"Internal tool error in {name}")
        return _error(req_id, -32603, "Internal tool error")
    if failed and len(text.encode("utf-8", errors="replace")) > MAX_RESULT_BYTES:
        text = "Error: Tool error exceeds 256 KiB. Check arguments and retry."
    return _result(req_id, {"content": [{"type": "text", "text": text}], "isError": failed})


class Session:
    """Keep lifecycle and pending calls local to one stdio connection."""

    def __init__(self, send: Callable[[Message], None] | None = None):
        self.version: str | None = None
        self.ready = False
        self.send = send
        self.pending: dict[str | int, Event] = {}
        self.lock = Lock()
        self.worker = ThreadPoolExecutor(max_workers=1) if send else None

    def _cancel_pending(self) -> None:
        with self.lock:
            for event in self.pending.values():
                event.set()

    def close(self) -> None:
        self._cancel_pending()
        if self.worker:
            self.worker.shutdown(wait=True, cancel_futures=True)
            with self.lock:
                self.pending.clear()

    def _send(self, message: Message) -> None:
        assert self.send is not None
        try:
            self.send(message)
        except BrokenPipeError:
            self._cancel_pending()
            raise CancelledError from None

    def _run(self, req_id: str | int, name: str, args: Message, event: Event,
             token: str | int | None) -> None:

        def notify(done: int, total: int) -> None:
            if not event.is_set():
                self._send({"jsonrpc": "2.0", "method": "notifications/progress",
                           "params": {"progressToken": token, "progress": done, "total": total}})

        cancel_ctx = operation.cancelled.set(event)
        progress_ctx = operation.progress.set(notify if token is not None else None)
        try:
            response = _call(req_id, name, args)
            if not event.is_set():
                self._send(response)
        except CancelledError:
            pass
        finally:
            operation.progress.reset(progress_ctx)
            operation.cancelled.reset(cancel_ctx)
            with self.lock:
                self.pending.pop(req_id, None)

    def _notification(self, method: str, params: Message) -> None:
        if method == "notifications/initialized" and self.version:
            self.ready = True
        elif method == "notifications/cancelled":
            target = params.get("requestId")
            if type(target) in (str, int):
                with self.lock:
                    if target in self.pending:
                        self.pending[target].set()

    def handle(self, message: Any) -> Message | None:
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
            return _error(None, -32600, "Invalid Request")
        method = message.get("method")
        req_id = message.get("id")
        if not isinstance(method, str) or not method or "result" in message or "error" in message:
            return _error(None, -32600, "Invalid Request")
        params = message.get("params", {})
        if "id" not in message:
            if isinstance(params, dict):
                self._notification(method, params)
            return None  # Never run tools or return replies for notifications.
        if type(req_id) not in (int, str):
            return _error(None, -32600, "Invalid request ID")
        if not isinstance(params, dict):
            return _error(req_id, -32602, "Expected an object for params")
        with self.lock:
            if req_id in self.pending:
                return _error(req_id, -32600, "Request ID already active")
        if method == "ping":
            return _result(req_id, {})
        if method == "initialize":
            if self.version:
                return _error(req_id, -32600, "Already initialized")
            requested = params.get("protocolVersion")
            info = params.get("clientInfo")
            if (not isinstance(requested, str) or not requested
                    or not isinstance(params.get("capabilities"), dict)
                    or not isinstance(info, dict)
                    or not all(isinstance(info.get(k), str) for k in ("name", "version"))):
                return _error(req_id, -32602, "Expected protocolVersion, capabilities and clientInfo")
            self.version = requested if requested in SUPPORTED else PROTOCOL_VERSION
            return _result(req_id, {
                "protocolVersion": self.version, "capabilities": {"tools": {}},
                "serverInfo": {"name": "open-weather-mcp", "version": __version__},
                "instructions": (
                    "Use this server's tools for all weather and EPW requests. "
                    "For TMY, TMYx or typical-year EPW files, always call "
                    "download_tmy_epw; do not use web search or shell downloads. "
                    "For a specific actual year, call export_epw_weather. "
                    "export_tmy_epw_weather is only a labelled ERA5 fallback. "
                    "Weather files are saved by the server under the export "
                    "directory; pass a bare output_path filename ending in .epw."
                ),
            })
        if method not in ("tools/list", "tools/call"):
            return _error(req_id, -32601, "Method not found")
        if not self.ready:
            return _error(req_id, -32002, "Complete initialize and notifications/initialized first")
        if method == "tools/list":
            tools = public_tool_list()
            if self.version != "2024-11-05":
                for tool in tools:
                    writes = "output_path" in tool["inputSchema"]["properties"]
                    tool["annotations"] = {"readOnlyHint": not writes, "destructiveHint": writes,
                                           "openWorldHint": True}
            return _result(req_id, {"tools": tools})
        name = params.get("name")
        args = params.get("arguments", {})
        meta = params.get("_meta", {})
        if not isinstance(name, str) or name not in HANDLERS:
            return _error(req_id, -32602, "Unknown or missing tool name")
        if not isinstance(args, dict) or not isinstance(meta, dict):
            return _error(req_id, -32602, "Expected objects for arguments and _meta")
        token = meta.get("progressToken")
        if token is not None and type(token) not in (str, int):
            return _error(req_id, -32602, "Invalid progress token")
        if self.worker is None:
            return _call(req_id, name, args)
        with self.lock:
            if len(self.pending) >= MAX_PENDING:
                return _error(req_id, -32000, "Tool queue full. Retry later.")
            event = self.pending[req_id] = Event()
        self.worker.submit(self._run, req_id, name, args, event, token)
        return None


# Synchronous entry point for callers embedding a single session.
handle = Session().handle


def _invalid_constant(value: str):
    raise ValueError(value)


def main() -> None:
    output_lock = Lock()
    disconnected = Event()

    def send(response: Message) -> None:
        line = json.dumps(response, allow_nan=False) + "\n"
        with output_lock:
            if disconnected.is_set():
                raise BrokenPipeError
            try:
                sys.stdout.buffer.write(line.encode("utf-8"))
                sys.stdout.buffer.flush()
            except OSError:
                # Windows raises OSError (not BrokenPipeError) for a closed
                # pipe, and a failed flush at shutdown exits 120. Point fd 1
                # at devnull so interpreter shutdown flushes harmlessly.
                disconnected.set()
                try:
                    devnull = os.open(os.devnull, os.O_WRONLY)
                    os.dup2(devnull, sys.stdout.fileno())
                except OSError:
                    pass
                raise BrokenPipeError from None

    session = Session(send)
    try:
        stream = sys.stdin.buffer
        while not disconnected.is_set() and (line := stream.readline(MAX_FRAME_BYTES + 1)):
            if disconnected.is_set():
                break
            if len(line) > MAX_FRAME_BYTES:
                # Drain this frame without parsing its tail as another request.
                while line and not line.endswith(b"\n"):
                    line = stream.readline(MAX_FRAME_BYTES + 1)
                send(_error(None, -32600, "Request exceeds 1 MiB"))
                continue
            try:
                message = json.loads(line.decode("utf-8"), parse_constant=_invalid_constant)
            except (ValueError, RecursionError):
                send(_error(None, -32700, "Parse error"))
                continue
            try:
                response = session.handle(message)
            except Exception:
                _diagnose("Internal request error")
                response = _error(None, -32603, "Internal error")
            if response is not None:
                send(response)
    except BrokenPipeError:
        pass
    finally:
        session.close()


if __name__ == "__main__":
    main()
