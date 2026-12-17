"""HTTP layer: POST /tools/<name>, GET /tools, POST /reset.

All tool errors return HTTP 200 with the {ok, ...} envelope so callers
always parse one response shape (request parsing is manual for the
same reason — FastAPI's default 422s would break the contract).

Security (V2 production overlay):
- JWT authentication from Authorization header (overrides assignment-mode)
- Fallback to assignment-mode (caller_id/role from request body) when JWT absent/invalid
- Centralized authorization via authz.py
- Input validation
- Rate limiting
- ToolError -> {ok:false, error:{code,message}} envelope
"""

import json
from typing import Tuple

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from .authz import authenticate
from .errors import ToolError, invalid_request, not_found, forbidden
from .store import Store
from .tools import HANDLERS, TOOL_DEFS
from .security import authenticate_jwt, rate_limit_check

app = FastAPI(title="Alcovia Tools", version="2.0.0")
store = Store()


def _ok(data: dict) -> JSONResponse:
    return JSONResponse({"ok": True, "data": data})


def _err(code: str, message: str) -> JSONResponse:
    return JSONResponse({"ok": False, "error": {"code": code, "message": message}})


async def _determine_identity(body: dict, headers: dict) -> Tuple[str, str]:
    """Determine (caller_id, role) using JWT first, then assignment-mode fallback.
    
    Returns (caller_id, role) on success.
    Raises ValueError on failure (which call_tool converts to HTTP error).
    """
    # 1. Attempt JWT authentication first (production mode)
    auth_result = authenticate_jwt(body, headers)

    if auth_result.use_jwt:
        # Production mode: JWT-derived identity
        caller_id = auth_result.caller_id  # type: ignore
        role = auth_result.role  # type: ignore
        # Rate limit after we know the subject
        if not rate_limit_check(caller_id, limit=100, window_seconds=60):
            raise ValueError("rate limit exceeded")
        return (caller_id, role)
    else:
        # Assignment-mode fallback (backward compatible)
        body_caller_id = body.get("caller_id") or ""
        body_role = body.get("role") or ""

        if not body_caller_id or not body_role:
            raise ValueError("caller_id and role are required (assignment mode)")

        if body_role not in ("teen", "parent", "coach"):
            raise ValueError(f"role must be one of: teen, parent, coach, got: {body_role}")

        caller_id = str(body_caller_id).upper()
        role = str(body_role)

        # Rate limit assignment mode
        if not rate_limit_check(caller_id, limit=60, window_seconds=60):
            raise ValueError("rate limit exceeded")

        return (caller_id, role)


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
    """Dispatch a tool call with centralized auth + authorization.

    Security flow:
    1. Parse request body
    2. Determine identity (JWT -> production; body fields -> assignment-mode)
    3. Centralized authorization via authz.py (authenticate -> Caller object)
    4. Tool handler execution (ToolError -> envelope)
    5. Error envelope conversion
    """

    # 1. Parse request body
    try:
        body = json.loads(await request.body())
    except (ValueError, UnicodeDecodeError):
        return _err("invalid_request", "request body must be valid JSON")

    if not isinstance(body, dict):
        return _err("invalid_request", "request body must be a JSON object")

    # 2. Determine caller identity and mode
    try:
        caller_id, role = await _determine_identity(body, dict(request.headers))
    except ValueError as e:
        return _err("invalid_request", str(e))

    # 3. Centralized authorization
    # This checks that caller_id exists in the dataset and matches the role namespace
    try:
        caller_obj = authenticate(store, caller_id, role)
    except ToolError as e:
        return _err(e.code, e.message)

    # 4. Extract args and look up handler
    args = body.get("args", {})
    if not isinstance(args, dict):
        return _err("invalid_request", "args must be a JSON object")

    # 5. Look up handler and execute
    from .tools import HANDLERS
    handler = HANDLERS.get(tool_name)
    if handler is None:
        return _err("not_found", f"unknown tool: {tool_name}. Available tools: {sorted(HANDLERS)}")

    # Execute the handler with (store, Caller object, args)
    # All handlers share the signature: handler(store, Caller, args) -> dict
    # The handler's return dict is passed through as {"ok": True, "data": result}
    # Handler errors are raised as ToolError exceptions
    try:
        result = handler(store, caller_obj, args)
        if not isinstance(result, dict):
            return _err("invalid_request", "tool did not return a dict response")
        return _ok(result)
    except ToolError as e:
        return _err(e.code, e.message)
    except Exception as e:
        return _err("invalid_request", f"handler error: {str(e)}")
