"""Read-only MCP server over the Wardline DuckDB warehouse.

JSON-RPC 2.0 over stdio. Tools can read the warehouse. They cannot write it,
the approvals log, or a CRM.
"""

from __future__ import annotations

import json
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Any

import duckdb

from wardline.config import DUCKDB_PATH
from wardline.quality import run_quality_gates

PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "wardline-mcp", "version": "0.1.0"}
HEALTH_RANKS = {"Red": 3, "Yellow": 2, "Green": 1}
DEFAULT_AT_RISK_LIMIT = 20
MAX_AT_RISK_LIMIT = 160

MCP_TOOLS: list[dict[str, Any]] = [
    {
        "name": "get_account_360",
        "description": (
            "Return one account from the synthetic Wardline warehouse: identity, "
            "reconciled ARR, health, routed signals, and CRM patches."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "account_id": {
                    "type": "string",
                    "description": "Company key, canonical domain, or account name.",
                }
            },
            "required": ["account_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "list_at_risk_customers",
        "description": (
            "List customers at or above a health rank. Red is 3, Yellow is 2, and Green is 1. "
            "The default min_score is 2, so Red and Yellow customers are returned."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": MAX_AT_RISK_LIMIT,
                    "default": DEFAULT_AT_RISK_LIMIT,
                },
                "min_score": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 3,
                    "default": 2,
                },
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "list_routed_signals",
        "description": (
            "List routed buying signals. Optional owner matches the assigned owner. "
            "Optional since keeps signals whose SLA deadline is on or after that date."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "owner": {"type": "string"},
                "since": {
                    "type": "string",
                    "description": "ISO date or timestamp. Compared with sla_deadline.",
                },
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "explain_patch",
        "description": (
            "Explain one dry-run CRM patch: before value, after value, reason, "
            "and the latest local approval if one exists."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"patch_id": {"type": "string"}},
            "required": ["patch_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_quality_report",
        "description": "Run the named quality gates in memory and return the pass or fail report.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
]


class MCPToolError(Exception):
    """Raised when a tool name or its arguments are invalid."""

    def __init__(self, message: str, *, code: int = -32602) -> None:
        super().__init__(message)
        self.message = message
        self.code = code


def list_mcp_tools() -> list[dict[str, Any]]:
    return MCP_TOOLS


def connect_readonly(db_path: Path = DUCKDB_PATH) -> duckdb.DuckDBPyConnection:
    if not db_path.exists():
        raise FileNotFoundError(
            f"Warehouse not found at {db_path}. Run the build scripts before starting the MCP server."
        )
    return duckdb.connect(str(db_path), read_only=True)


def _json_ready(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(key): _json_ready(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_ready(item) for item in value]
    if hasattr(value, "item"):
        try:
            return _json_ready(value.item())
        except (ValueError, AttributeError):
            return str(value)
    return value


def _rows(con: duckdb.DuckDBPyConnection, sql: str, params: list[Any] | None = None) -> list[dict[str, Any]]:
    result = con.execute(sql, params or [])
    columns = [item[0] for item in result.description]
    return [{column: _json_ready(value) for column, value in zip(columns, row)} for row in result.fetchall()]


def _require_object(arguments: Any) -> dict[str, Any]:
    if arguments is None:
        return {}
    if not isinstance(arguments, dict):
        raise MCPToolError("Tool arguments must be a JSON object.")
    return arguments


def _clean_json_value(value: object) -> str:
    if value is None:
        return ""
    text = str(value)
    if len(text) >= 2 and text[0] == '"' and text[-1] == '"':
        try:
            loaded = json.loads(text)
        except json.JSONDecodeError:
            return text
        return "" if loaded is None else str(loaded)
    return text


def _table_exists(con: duckdb.DuckDBPyConnection, schema: str, name: str) -> bool:
    rows = con.execute(
        """
        SELECT COUNT(*)
        FROM information_schema.tables
        WHERE table_schema = ? AND table_name = ?
        """,
        [schema, name],
    ).fetchone()
    return bool(rows and rows[0])


def get_account_360(con: duckdb.DuckDBPyConnection, account_id: Any) -> dict[str, Any]:
    if not isinstance(account_id, str) or not account_id.strip():
        raise MCPToolError("'account_id' (string) is required.")
    needle = account_id.strip()
    matches = _rows(
        con,
        """
        SELECT company_key, canonical_name, canonical_domain, is_customer, plan
        FROM raw.canonical_companies
        WHERE lower(company_key) = lower(?)
           OR lower(canonical_domain) = lower(?)
           OR lower(canonical_name) = lower(?)
        """,
        [needle, needle, needle],
    )
    if not matches:
        raise MCPToolError(f"Account '{needle}' was not found.")
    if len(matches) > 1:
        raise MCPToolError(f"Account '{needle}' matched more than one company.")
    account = matches[0]
    domain = account["canonical_domain"]
    health = _rows(
        con,
        """
        SELECT health_score, csm, owner_ae, plan_tier, renewal_date, true_arr,
               true_arr_at_risk, risk_drivers, onboarding_status
        FROM processed.build4_customer_health
        WHERE canonical_domain = ?
        """,
        [domain],
    )
    revenue = _rows(
        con,
        """
        SELECT recommended_acv, recommended_source, sf_acv, stripe_acv,
               dollar_variance, discrepancy_codes
        FROM processed.build3_revenue_reconciliation
        WHERE canonical_domain = ?
        """,
        [domain],
    )
    signals = _rows(
        con,
        """
        SELECT signal_id, signal_type, priority, owner, owner_role,
               routing_destination, sla_deadline, reason_code
        FROM processed.build2_routed_signals
        WHERE canonical_domain = ?
        ORDER BY priority, signal_id
        """,
        [domain],
    )
    patches = _rows(
        con,
        """
        SELECT patch_id, target_system, field, current_value, proposed_value,
               system_of_record, reason
        FROM (
            SELECT unnest(patches, recursive := true)
            FROM processed.build3_sync_patch_plan
        )
        WHERE canonical_domain = ?
        ORDER BY field, patch_id
        """,
        [domain],
    )
    for patch in patches:
        patch["before_value"] = _clean_json_value(patch.pop("current_value"))
        patch["after_value"] = _clean_json_value(patch.pop("proposed_value"))
    return {
        "synthetic": True,
        "account": account,
        "health": health[0] if health else None,
        "revenue": revenue[0] if revenue else None,
        "routed_signals": signals,
        "patches": patches,
    }


def list_at_risk_customers(
    con: duckdb.DuckDBPyConnection,
    limit: Any = DEFAULT_AT_RISK_LIMIT,
    min_score: Any = 2,
) -> dict[str, Any]:
    if isinstance(limit, bool) or not isinstance(limit, int):
        raise MCPToolError("'limit' must be an integer.")
    if limit < 1 or limit > MAX_AT_RISK_LIMIT:
        raise MCPToolError(f"'limit' must be between 1 and {MAX_AT_RISK_LIMIT}.")
    if isinstance(min_score, bool) or not isinstance(min_score, int):
        raise MCPToolError("'min_score' must be an integer.")
    if min_score not in (1, 2, 3):
        raise MCPToolError("'min_score' must be 1, 2, or 3.")
    allowed = [name for name, rank in HEALTH_RANKS.items() if rank >= min_score]
    placeholders = ", ".join("?" for _ in allowed)
    rows = _rows(
        con,
        f"""
        SELECT canonical_account_name, canonical_domain, company_key, health_score,
               csm, renewal_date, true_arr_at_risk, risk_drivers
        FROM processed.build4_customer_health
        WHERE health_score IN ({placeholders})
        ORDER BY
            CASE health_score WHEN 'Red' THEN 3 WHEN 'Yellow' THEN 2 ELSE 1 END DESC,
            true_arr_at_risk DESC,
            canonical_account_name
        LIMIT ?
        """,
        [*allowed, limit],
    )
    return {
        "synthetic": True,
        "count": len(rows),
        "limit": limit,
        "min_score": min_score,
        "customers": rows,
    }


def list_routed_signals(
    con: duckdb.DuckDBPyConnection,
    owner: Any = None,
    since: Any = None,
) -> dict[str, Any]:
    clauses = []
    params: list[Any] = []
    if owner is not None:
        if not isinstance(owner, str) or not owner.strip():
            raise MCPToolError("'owner' must be a non-empty string.")
        clauses.append("lower(owner) = lower(?)")
        params.append(owner.strip())
    if since is not None:
        if not isinstance(since, str) or not since.strip():
            raise MCPToolError("'since' must be an ISO date or timestamp.")
        try:
            parsed = datetime.fromisoformat(since.strip().replace("Z", "+00:00"))
        except ValueError as exc:
            raise MCPToolError("'since' must be an ISO date or timestamp.") from exc
        clauses.append("sla_deadline >= ?")
        params.append(parsed)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    rows = _rows(
        con,
        f"""
        SELECT signal_id, canonical_account_name, canonical_domain, signal_type,
               priority, owner, owner_role, routing_destination, sla_deadline, reason_code
        FROM processed.build2_routed_signals
        {where}
        ORDER BY sla_deadline, signal_id
        """,
        params,
    )
    return {"synthetic": True, "count": len(rows), "signals": rows}


def explain_patch(con: duckdb.DuckDBPyConnection, patch_id: Any) -> dict[str, Any]:
    if not isinstance(patch_id, str) or not patch_id.strip():
        raise MCPToolError("'patch_id' (string) is required.")
    rows = _rows(
        con,
        """
        SELECT patch_id, target_system, object_type, canonical_domain, field,
               current_value, proposed_value, system_of_record, reason, dry_run
        FROM (
            SELECT unnest(patches, recursive := true)
            FROM processed.build3_sync_patch_plan
        )
        WHERE patch_id = ?
        """,
        [patch_id.strip()],
    )
    if not rows:
        raise MCPToolError(f"Patch '{patch_id}' was not found.")
    patch = rows[0]
    patch["before_value"] = _clean_json_value(patch.pop("current_value"))
    patch["after_value"] = _clean_json_value(patch.pop("proposed_value"))
    latest = ""
    from wardline.demo import latest_approval_row

    stored = latest_approval_row(patch_id.strip())
    if stored:
        latest = str(stored.get("decision") or "")
    elif _table_exists(con, "demo", "crm_patch_approvals"):
        decisions = _rows(
            con,
            """
            SELECT decision
            FROM demo.crm_patch_approvals
            WHERE patch_id = ?
            ORDER BY decided_at DESC, approval_id DESC
            LIMIT 1
            """,
            [patch_id.strip()],
        )
        if decisions:
            latest = str(decisions[0]["decision"])
    patch["latest_decision"] = latest
    patch["synthetic"] = True
    return patch


def get_quality_report() -> dict[str, Any]:
    return run_quality_gates()


def execute_mcp_tool(
    con: duckdb.DuckDBPyConnection,
    name: str,
    arguments: dict[str, Any] | None = None,
) -> dict[str, Any]:
    args = _require_object(arguments)
    if name == "get_account_360":
        return get_account_360(con, args.get("account_id"))
    if name == "list_at_risk_customers":
        return list_at_risk_customers(
            con,
            limit=args.get("limit", DEFAULT_AT_RISK_LIMIT),
            min_score=args.get("min_score", 2),
        )
    if name == "list_routed_signals":
        return list_routed_signals(con, owner=args.get("owner"), since=args.get("since"))
    if name == "explain_patch":
        return explain_patch(con, args.get("patch_id"))
    if name == "get_quality_report":
        if args:
            raise MCPToolError("get_quality_report takes no arguments.")
        return get_quality_report()
    raise MCPToolError(f"Unknown MCP tool: '{name}'.", code=-32601)


def _jsonrpc_result(req_id: Any, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _jsonrpc_error(req_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}


def handle_jsonrpc_request(payload: Any, con: duckdb.DuckDBPyConnection) -> dict[str, Any] | None:
    if not isinstance(payload, dict) or payload.get("jsonrpc") != "2.0":
        return _jsonrpc_error(None, -32600, "Invalid Request: expected JSON-RPC 2.0 object.")

    req_id = payload.get("id")
    method = payload.get("method")
    params = payload.get("params") or {}

    if not isinstance(method, str):
        return _jsonrpc_error(req_id, -32600, "Invalid Request: missing string 'method'.")

    if method == "notifications/initialized":
        return None if req_id is None else _jsonrpc_result(req_id, {})

    if method == "ping":
        return _jsonrpc_result(req_id, {})

    if method == "initialize":
        return _jsonrpc_result(
            req_id,
            {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": SERVER_INFO,
            },
        )

    if method == "tools/list":
        return _jsonrpc_result(req_id, {"tools": list_mcp_tools()})

    if method == "tools/call":
        if not isinstance(params, dict):
            return _jsonrpc_error(req_id, -32602, "Invalid params: expected object with 'name' and 'arguments'.")
        tool_name = params.get("name")
        tool_args = params.get("arguments") or {}
        if not isinstance(tool_name, str) or not tool_name:
            return _jsonrpc_error(req_id, -32602, "Invalid params: 'name' must be a non-empty string.")
        try:
            data = execute_mcp_tool(con, tool_name, tool_args)
            return _jsonrpc_result(
                req_id,
                {
                    "content": [{"type": "text", "text": json.dumps(data, indent=2)}],
                    "structuredContent": data,
                    "isError": False,
                },
            )
        except MCPToolError as exc:
            return _jsonrpc_error(req_id, exc.code, exc.message)
        except Exception as exc:  # pragma: no cover
            return _jsonrpc_error(req_id, -32603, f"Internal tool error: {exc}")

    return _jsonrpc_error(req_id, -32601, f"Method not found: '{method}'.")


def run_stdio_server(db_path: Path = DUCKDB_PATH) -> None:
    con = connect_readonly(db_path)
    try:
        for raw_line in sys.stdin:
            line = raw_line.strip()
            if not line:
                continue
            try:
                message = json.loads(line)
            except json.JSONDecodeError:
                err = _jsonrpc_error(None, -32700, "Parse error: invalid JSON.")
                sys.stdout.write(json.dumps(err) + "\n")
                sys.stdout.flush()
                continue
            response = handle_jsonrpc_request(message, con)
            if response is not None:
                sys.stdout.write(json.dumps(response) + "\n")
                sys.stdout.flush()
    finally:
        con.close()
