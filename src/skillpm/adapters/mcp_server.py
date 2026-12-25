"""Zero-dependency, read-only stdio MCP server exposing installed OSC v0.3 (and v0.1/v0.2) skill cartridges.

Speaks standard JSON-RPC 2.0 over newline-delimited stdin/stdout (`initialize`,
`tools/list`, `tools/call`). Never executes bundled scripts, never mutates the store,
and re-verifies canonical SHA-256 digests on every call.
"""
from __future__ import annotations

import json
from pathlib import Path
import sys
from typing import Any

from .. import __version__, catalog, formats
from ..manager import session

PROTOCOL_VERSION = "2024-11-05"

TOOLS = [
    {
        "name": "list_skills",
        "description": "List all active, integrity-verified Open Skill Cartridges installed in the local store.",
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
    },
    {
        "name": "search_cards",
        "description": "Search verified API memory cards across one installed skill (or all installed skills).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "API symbol, error text, or task keywords"},
                "package": {"type": "string", "description": "Optional skill name or publisher/name"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 25, "default": 5},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_card",
        "description": "Fetch the full verified content of a single card by package name and card ID.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "package": {"type": "string"},
                "card_id": {"type": "string"},
            },
            "required": ["package", "card_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "plan_skill",
        "description": "Compute a verified request-time skill plan (cards_only vs cards_plus_reflex) without loading weights.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "package": {"type": "string"},
                "model": {"type": "string", "default": ""},
                "revision": {"type": "string"},
                "output_contract": {"type": "string", "enum": list(formats.CONTRACTS), "default": "any"},
                "allow_reflex": {"type": "boolean", "default": False},
            },
            "required": ["package"],
            "additionalProperties": False,
        },
    },
]


def _call_tool(home: Path, name: str, args: dict[str, Any]) -> dict[str, Any]:
    with session(home) as db:
        if name == "list_skills":
            return {"skills": db.listing(cached=False)}
        if name == "search_cards":
            query = str(args.get("query") or "")
            limit = int(args.get("limit", 5))
            pkg = args.get("package")
            if pkg:
                return db.search(str(pkg), query, limit)
            combined: list[dict[str, Any]] = []
            for row in db.listing(cached=False):
                res = db.search(row["id"], query, limit)
                for h in res["hits"]:
                    item = dict(h)
                    item["package"] = row["id"]
                    combined.append(item)
            combined.sort(key=lambda r: (-int(r.get("score", 0)), r["package"], r["id"]))
            return {"query": query, "hits": combined[:limit]}
        if name == "get_card":
            pkg = str(args["package"])
            card_id = str(args["card_id"])
            m, obj = db.current(pkg)
            with (obj / formats.CARDS).open("rb") as fh:
                for line in fh:
                    if not line.strip():
                        continue
                    row = catalog.decode(line)
                    if row["id"] == card_id:
                        return {"package": catalog.identity(m), "version": m["version"], "card": row}
            raise ValueError(f"Card {card_id!r} not found in {pkg!r}")
        if name == "plan_skill":
            return db.plan(
                str(args["package"]),
                model=str(args.get("model") or ""),
                revision=args.get("revision"),
                contract=str(args.get("output_contract") or "any"),
                allow_reflex=bool(args.get("allow_reflex", False)),
            )
    raise ValueError(f"Unknown tool: {name}")


def handle_message(home: Path, msg: dict[str, Any]) -> dict[str, Any] | None:
    """Process one JSON-RPC 2.0 MCP message and return a response dict (or None for notifications)."""
    method = msg.get("method")
    req_id = msg.get("id")
    params = msg.get("params") or {}

    if method == "notifications/initialized" or req_id is None and method in ("notifications/cancelled",):
        return None

    try:
        if method == "initialize":
            result = {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "osc-skillpm", "version": __version__},
            }
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": TOOLS}
        elif method == "tools/call":
            tool_name = params.get("name")
            tool_args = params.get("arguments") or {}
            payload = _call_tool(home, tool_name, tool_args)
            result = {
                "content": [{"type": "text", "text": json.dumps(payload, indent=2, sort_keys=True)}],
                "isError": False,
            }
        else:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32601, "message": f"Method not found: {method}"},
            }
        return {"jsonrpc": "2.0", "id": req_id, "result": result}
    except Exception as exc:
        if method == "tools/call":
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps({"error": str(exc)})}],
                    "isError": True,
                },
            }
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32000, "message": str(exc)},
        }


def serve_stdio(home: Path) -> int:
    """Run the newline-delimited JSON-RPC 2.0 MCP loop on stdin/stdout."""
    home = Path(home).expanduser().absolute()
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError as exc:
            err = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": f"Parse error: {exc}"}}
            sys.stdout.write(json.dumps(err) + "\n")
            sys.stdout.flush()
            continue
        resp = handle_message(home, msg)
        if resp is not None:
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()
    return 0
