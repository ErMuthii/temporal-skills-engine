"""Launch pinned Colab MCP with IPv4 and startup-visible notebook controls.

The upstream server binds ``localhost`` with port 0, which can allocate separate
IPv6 and IPv4 ports on macOS. It advertises only the first port to Colab. Binding
to 127.0.0.1 keeps the advertised port and browser's IPv4 connection aligned.
The stable discovery/call tools also support clients that do not refresh the
tool list after the browser connects. Notebook schemas still come from Colab.
"""

from typing import Any

import colab_mcp
from colab_mcp import session
from colab_mcp.websocket_server import ColabWebSocketServer


class IPv4ColabWebSocketServer(ColabWebSocketServer):
    def __init__(self) -> None:
        super().__init__(host="127.0.0.1")


class StableColabSessionProxy(session.ColabSessionProxy):
    async def start_proxy_server(self) -> None:
        await super().start_proxy_server()
        proxy_client = self.middleware[0].proxy_client

        def connected_client():
            if not proxy_client.is_connected():
                raise RuntimeError(
                    "Colab is disconnected. Call open_colab_browser_connection "
                    "and approve the browser connection first."
                )
            return proxy_client.client_factory()

        async def list_colab_tools() -> dict[str, Any]:
            """Get live Colab notebook tool names, descriptions and input schemas.

            Call this after connecting, then use call_colab_tool with the exact
            advertised name and arguments. This tool is visible before connection.
            """
            client = connected_client()
            notebook_tools = await client.list_tools()
            return {
                "tools": [
                    tool.model_dump(mode="json", by_alias=True, exclude_none=True)
                    for tool in notebook_tools
                ]
            }

        async def call_colab_tool(
            tool_name: str, arguments: dict[str, Any]
        ) -> dict[str, Any]:
            """Call one live Colab notebook tool using its advertised input schema.

            Read list_colab_tools first; do not guess tool names or arguments.
            Returns the full notebook MCP result, including its isError flag.
            """
            client = connected_client()
            advertised = {tool.name for tool in await client.list_tools()}
            if tool_name not in advertised:
                raise ValueError("Unknown notebook tool; read list_colab_tools first.")
            result = await client.call_tool_mcp(tool_name, arguments)
            return result.model_dump(mode="json", by_alias=True, exclude_none=True)

        # Register on the root before its first tools/list request. Keep the
        # upstream proxy so clients supporting dynamic lists still work normally.
        colab_mcp.mcp.tool(list_colab_tools)
        colab_mcp.mcp.tool(call_colab_tool)


def main() -> None:
    session.ColabWebSocketServer = IPv4ColabWebSocketServer
    colab_mcp.ColabSessionProxy = StableColabSessionProxy
    colab_mcp.main()


if __name__ == "__main__":
    main()
