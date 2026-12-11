"""Verify Frame can initialize the installed stdio server without contacting TMDB."""

import asyncio

from mcp import ClientSession, stdio_client

from backend.movie_search import screenward_server


async def check():
    stage = "locate runtime"
    print(f"[screenward/check] {stage}", flush=True)
    try:
        server = screenward_server("offline-build-check")
        stage = "spawn"
        print(f"[screenward/check] {stage} node={server.command} entrypoint={server.args[0]}", flush=True)
        async with asyncio.timeout(30), stdio_client(server) as streams, ClientSession(*streams) as session:
            stage = "initialize"
            print(f"[screenward/check] {stage}", flush=True)
            await session.initialize()
            stage = "list_tools"
            print(f"[screenward/check] {stage}", flush=True)
            tools = await session.list_tools()
            required = {"advanced_search", "search_by_keyword", "search_movies"}
            missing = required.difference(tool.name for tool in tools.tools)
            if missing:
                raise RuntimeError(f"Screenward is missing search tools: {', '.join(sorted(missing))}")
            stage = "shutdown"
    except Exception:
        print(f"[screenward/check] FAILED stage={stage}", flush=True)
        raise
    print("Screenward MCP initialized and all three search tools are available.")


if __name__ == "__main__":
    asyncio.run(check())
