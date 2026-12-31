from __future__ import annotations

import duckdb
import pytest

from wardline.config import DUCKDB_PATH
from wardline.mcp_server import (
    MCPToolError,
    connect_readonly,
    execute_mcp_tool,
    handle_jsonrpc_request,
    list_mcp_tools,
)


@pytest.fixture
def warehouse():
    con = connect_readonly(DUCKDB_PATH)
    try:
        yield con
    finally:
        con.close()


def test_tools_list_names_the_five_read_tools() -> None:
    names = [tool["name"] for tool in list_mcp_tools()]
    assert names == [
        "get_account_360",
        "list_at_risk_customers",
        "list_routed_signals",
        "explain_patch",
        "get_quality_report",
    ]


def test_get_account_360_returns_health_revenue_and_signals(warehouse) -> None:
    result = execute_mcp_tool(warehouse, "get_account_360", {"account_id": "Aperture Pay"})
    assert result["synthetic"] is True
    assert result["account"]["canonical_domain"] == "aperture.net"
    assert result["health"]["health_score"] == "Red"
    assert result["revenue"]["recommended_acv"] == 120000
    assert isinstance(result["routed_signals"], list)
    assert isinstance(result["patches"], list)


def test_list_at_risk_customers_defaults_to_red_and_yellow(warehouse) -> None:
    result = execute_mcp_tool(warehouse, "list_at_risk_customers", {"limit": 5})
    assert result["count"] == 5
    assert result["min_score"] == 2
    assert {row["health_score"] for row in result["customers"]} <= {"Red", "Yellow"}
    red_only = execute_mcp_tool(warehouse, "list_at_risk_customers", {"min_score": 3, "limit": 160})
    assert red_only["count"] == 18
    assert {row["health_score"] for row in red_only["customers"]} == {"Red"}


def test_list_routed_signals_filters_owner_and_since(warehouse) -> None:
    all_signals = execute_mcp_tool(warehouse, "list_routed_signals", {})
    assert all_signals["count"] == 165
    owned = execute_mcp_tool(warehouse, "list_routed_signals", {"owner": "Camila Ruiz"})
    assert owned["count"] > 0
    assert {row["owner"] for row in owned["signals"]} == {"Camila Ruiz"}
    later = execute_mcp_tool(warehouse, "list_routed_signals", {"since": "2026-12-29"})
    assert later["count"] < all_signals["count"]
    assert all(row["sla_deadline"] >= "2026-12-29" for row in later["signals"])


def test_explain_patch_returns_before_after_and_reason(warehouse) -> None:
    patch_id = warehouse.execute(
        "SELECT patch_id FROM (SELECT unnest(patches, recursive := true) FROM processed.build3_sync_patch_plan) LIMIT 1"
    ).fetchone()[0]
    result = execute_mcp_tool(warehouse, "explain_patch", {"patch_id": patch_id})
    assert result["patch_id"] == patch_id
    assert result["before_value"]
    assert result["after_value"]
    assert result["reason"]
    assert result["dry_run"] is True
    assert "latest_decision" in result


def test_get_quality_report_passes_without_writing(warehouse, tmp_path) -> None:
    before = DUCKDB_PATH.stat().st_mtime
    result = execute_mcp_tool(warehouse, "get_quality_report", {})
    assert result["passed"] is True
    assert result["gate_count"] == 17
    assert result["failed_count"] == 0
    assert DUCKDB_PATH.stat().st_mtime == before


def test_unknown_tool_is_rejected(warehouse) -> None:
    with pytest.raises(MCPToolError, match="Unknown MCP tool"):
        execute_mcp_tool(warehouse, "write_crm", {})
    response = handle_jsonrpc_request(
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "write_crm", "arguments": {}}},
        warehouse,
    )
    assert response["error"]["code"] == -32601


def test_bad_arguments_are_rejected(warehouse) -> None:
    with pytest.raises(MCPToolError, match="account_id"):
        execute_mcp_tool(warehouse, "get_account_360", {})
    with pytest.raises(MCPToolError, match="limit"):
        execute_mcp_tool(warehouse, "list_at_risk_customers", {"limit": 0})
    with pytest.raises(MCPToolError, match="min_score"):
        execute_mcp_tool(warehouse, "list_at_risk_customers", {"min_score": 9})
    with pytest.raises(MCPToolError, match="since"):
        execute_mcp_tool(warehouse, "list_routed_signals", {"since": "not-a-date"})
    with pytest.raises(MCPToolError, match="patch_id"):
        execute_mcp_tool(warehouse, "explain_patch", {})
    response = handle_jsonrpc_request(
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": "get_account_360", "arguments": {"account_id": ""}},
        },
        warehouse,
    )
    assert response["error"]["code"] == -32602


def test_warehouse_connection_is_read_only(warehouse) -> None:
    with pytest.raises(duckdb.Error):
        warehouse.execute("CREATE TABLE processed.mcp_should_not_write (id INTEGER)")
