"""The HTTP service: POST /tools/<name>, GET /tools, POST /reset.

Run with: uvicorn app.main:app
"""
import logging

from fastapi import FastAPI, Request

from app import data, tools
from app.access import ToolError

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
log = logging.getLogger("alcovia")

app = FastAPI(title="Alcovia assistant tools")
state = {"d": data.load()}  # cleaned data in memory; actions change it, /reset reloads it


def ok(payload):
    return {"ok": True, "data": payload}


def error(code, message):
    return {"ok": False, "error": {"code": code, "message": message}}


# Endpoints are async on purpose: they run one at a time on the event loop,
# so two actions can never change the data at the same moment.

@app.post("/tools/{tool_name}")
async def call_tool(tool_name: str, request: Request):
    tool = tools.TOOLS.get(tool_name)
    if tool is None:
        return error("not_found", f"Unknown tool '{tool_name}'. GET /tools lists the available tools.")
    try:
        body = await request.json()
    except ValueError:
        return error("invalid_request", "The request body must be JSON.")
    if not isinstance(body, dict):
        return error("invalid_request", "The request body must be a JSON object.")

    caller_id, role, args = body.get("caller_id"), body.get("role"), body.get("args", {})
    if not isinstance(caller_id, str) or not caller_id:
        return error("invalid_request", "caller_id is required.")
    if not isinstance(role, str) or not role:
        return error("invalid_request", "role is required.")
    if not isinstance(args, dict):
        return error("invalid_request", "args must be a JSON object.")
    allowed = tool["parameters"]["properties"]
    unknown = sorted(set(args) - set(allowed))
    if unknown:  # catches typos like "studentId" instead of silently ignoring them
        return error("invalid_request", f"Unknown argument(s): {', '.join(unknown)}. "
                                        f"{tool_name} accepts: {', '.join(allowed) or 'no arguments'}.")

    try:
        return ok(tool["fn"](state["d"], caller_id, role, args))
    except ToolError as e:
        return error(e.code, e.message)
    except Exception:
        log.exception("Unexpected error in %s", tool_name)
        return error("invalid_request", "Unexpected server error.")


@app.get("/tools")
async def list_tools():
    return {"tools": [{"name": name, "description": t["description"], "parameters": t["parameters"]}
                      for name, t in tools.TOOLS.items()]}


@app.post("/reset")
async def reset():
    state["d"] = data.load()
    tools.ACTIONS_LOG.write_text("", encoding="utf-8")
    return ok({"reset": True})
