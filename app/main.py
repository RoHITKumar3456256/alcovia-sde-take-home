"""HTTP layer: POST /tools/<name>, GET /tools, POST /reset.

All tool errors return HTTP 200 with the {ok, ...} envelope so callers
always parse one response shape (request parsing is manual for the
same reason — FastAPI's default 422s would break the contract).
"""

import json

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from .authz import authenticate
from .errors import ToolError, invalid_request, not_found
from .store import Store
from .tools import HANDLERS, TOOL_DEFS

app = FastAPI(title="Alcovia Tools", version="1.0.0")
store = Store()


def _ok(data: dict) -> JSONResponse:
    return JSONResponse({"ok": True, "data": data})


def _err(error: ToolError) -> JSONResponse:
    return JSONResponse(
        {"ok": False, "error": {"code": error.code, "message": error.message}}
    )


@app.get("/tools")
def list_tools():
    tools = [
        {
            "name": t["name"],
            "description": t["description"],
            "parameters": t["parameters"],
            "input_schema": t["parameters"],
        }
        for t in TOOL_DEFS
    ]
    return _ok({"tools": tools})


@app.post("/reset")
def reset():
    with store.lock:
        store.reset()
    return _ok({"reset": True})


@app.post("/tools/{tool_name}")
async def call_tool(tool_name: str, request: Request):
    try:
        handler = HANDLERS.get(tool_name)
        if handler is None:
            raise not_found(
                f"unknown tool: {tool_name}. Available tools: {sorted(HANDLERS)}"
            )
        try:
            body = json.loads(await request.body())
        except (ValueError, UnicodeDecodeError):
            raise invalid_request("request body must be valid JSON")
        if not isinstance(body, dict):
            raise invalid_request("request body must be a JSON object")
        args = body.get("args", {})
        if args is None:
            args = {}
        if not isinstance(args, dict):
            raise invalid_request("args must be a JSON object")
        caller = authenticate(store, body.get("caller_id"), body.get("role"))
        with store.lock:
            data = handler(store, caller, args)
        return _ok(data)
    except ToolError as exc:
        return _err(exc)


@app.get("/")
def root():
    return _ok({"service": "Alcovia Tools", "tools": sorted(HANDLERS)})


@app.get("/health")
def health():
    return _ok({"status": "ok", "now": store.now.isoformat()})
