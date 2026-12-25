"""The agents' MCP client. It speaks the real protocol to a server in the same process."""

import asyncio
import uuid
from collections.abc import Callable
from typing import Any

from mcp import Client
from sqlalchemy.orm import Session

from app.tools.server import build_server


class ToolCallError(Exception):
    """The tool could not run at all (as opposed to refusing)."""


class ToolClient:
    """Calls tools as one employee. Call it from synchronous code only."""

    def __init__(self, session_factory: Callable[[], Session], user_id: uuid.UUID) -> None:
        self.server = build_server(session_factory, user_id)

    def call(self, tool: str, **arguments: Any) -> dict[str, Any]:
        async def run() -> Any:
            async with Client(self.server) as client:
                return await client.call_tool(tool, arguments)

        result = asyncio.run(run())
        if result.is_error or result.structured_content is None:
            raise ToolCallError(f"The tool {tool} failed.")
        return result.structured_content
