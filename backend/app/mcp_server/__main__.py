"""Run the MCP server on localhost: uv run python -m app.mcp_server"""

import uvicorn

from app.config import get_settings
from app.mcp_server.server import mcp


def main() -> None:
    settings = get_settings()
    app = mcp.streamable_http_app(host=settings.mcp_host)
    uvicorn.run(app, host=settings.mcp_host, port=settings.mcp_port)


if __name__ == "__main__":
    main()
