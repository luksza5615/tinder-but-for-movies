"""Verify Frame can initialize the installed stdio server without contacting TMDB."""

import asyncio

from mcp import ClientSession, stdio_client

from backend.movie_search import screenward_server


async def check():
    server = screenward_server("offline-build-check")
    async with asyncio.timeout(30), stdio_client(server) as streams, ClientSession(*streams) as session:
        await session.initialize()
        tools = await session.list_tools()
        required = {"advanced_search", "search_by_keyword", "search_movies"}
        missing = required.difference(tool.name for tool in tools.tools)
        if missing:
            raise RuntimeError(f"Screenward is missing search tools: {', '.join(sorted(missing))}")
    print("Screenward MCP initialized and all three search tools are available.")


if __name__ == "__main__":
    asyncio.run(check())
