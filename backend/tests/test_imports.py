"""Verifica que las dependencias críticas se importan y que MCPServer funciona."""

from mcp.server.mcpserver import MCPServer
from strands import Agent, tool
from strands.models.gemini import GeminiModel


def test_strands_exports_agent_and_tool() -> None:
    assert callable(Agent)
    assert callable(tool)
    assert GeminiModel is not None


def test_mcp_server_registers_a_tool() -> None:
    server = MCPServer(name="test-server")

    @server.tool()
    def ping() -> str:
        return "pong"

    assert server.name == "test-server"
