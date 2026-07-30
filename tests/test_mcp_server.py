import asyncio

from agent.mcp_server import mcp
from agent.registry import registry


def test_all_registry_tools_exposed_over_mcp():
    tools = asyncio.run(mcp.list_tools())
    mcp_names = {t.name for t in tools}
    registry_names = {t.name for t in registry.all()}
    assert mcp_names == registry_names


def test_mcp_tool_schema_has_expected_fields():
    tools = asyncio.run(mcp.list_tools())
    by_name = {t.name: t for t in tools}
    assert "rows" in by_name["generate_employee_csv"].inputSchema["properties"]
    assert "csv_path" in by_name["excel_import_csv"].inputSchema["properties"]


def test_mcp_tool_call_generates_csv(tmp_path):
    out = tmp_path / "employees.csv"
    result = asyncio.run(
        mcp.call_tool("generate_employee_csv", {"rows": 20, "path": str(out)})
    )
    assert out.exists()
    assert "\"success\": true" in result[0].text
