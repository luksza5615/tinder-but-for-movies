import asyncio
import json
from unittest.mock import AsyncMock

import httpx
import pytest
from mcp.types import CallToolResult, ReadResourceResult, TextContent, TextResourceContents

from backend import movie_search as search


def test_screenward_runtime_lookup(monkeypatch, tmp_path):
    entrypoint = tmp_path / "index.js"
    bundled = tmp_path / "node.exe"
    monkeypatch.setenv("SCREENWARD_ENTRYPOINT", str(entrypoint))
    monkeypatch.setattr(search, "BUNDLED_NODE", bundled)
    monkeypatch.setattr(search.shutil, "which", lambda name: None)
    with pytest.raises(search.SearchError, match="Node.js"):
        search.screenward_server("fixture")

    bundled.touch()
    with pytest.raises(search.SearchError, match="SCREENWARD_ENTRYPOINT"):
        search.screenward_server("fixture")

    entrypoint.touch()
    server = search.screenward_server("fixture")
    assert server.command == str(bundled)
    assert server.args == [str(entrypoint.resolve())]
    monkeypatch.setattr(search.shutil, "which", lambda name: "system-node")
    assert search.screenward_server("fixture").command == "system-node"


@pytest.mark.parametrize("model", [None, "example/model:free"])
def test_polish_prompt_to_screenward_cards(monkeypatch, model):
    if model is None:
        monkeypatch.delenv("OPENROUTER_MODEL", raising=False)
    else:
        monkeypatch.setenv("OPENROUTER_MODEL", model)
    query = "Zwróć mi polskie filmy z 2025 roku, z oceną powyżej 7/10"

    def model_reply(request):
        body = json.loads(request.content)
        assert request.url == "https://openrouter.ai/api/v1/chat/completions"
        assert request.headers["Authorization"] == "Bearer fixture"
        assert body["model"] == (model or "openrouter/free")
        assert body["provider"]["require_parameters"] is True
        assert body["messages"][-1] == {"role": "user", "content": query}
        assert body["tool_choice"]["function"]["name"] == "find_films"
        criteria = {"language": "pl", "year": 2025, "min_rating": 7, "above": True}
        call = {"function": {"name": "find_films", "arguments": json.dumps(criteria)}}
        return httpx.Response(200, json={"choices": [{"message": {"tool_calls": [call]}}]})

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(model_reply))
    monkeypatch.setattr(search.httpx, "AsyncClient", lambda **kwargs: mock_client)
    plan = asyncio.run(search.interpret(query, "fixture"))
    listing = "\n---\n".join(f"Film {i} (2025) - ID: {i}\nRating: 7/10\nOverview: Text." for i in [31, 32, 33, 33])
    session = AsyncMock()
    session.call_tool.return_value = CallToolResult(content=[TextContent(type="text", text=f"Found 4 movies:\n\n{listing}")])

    async def resource(uri):
        movie_id = int(str(uri).rsplit("/", 1)[1])
        data = {"title": f"Film {movie_id}", "rating": 7 if movie_id == 31 else 7.01,
                "releaseDate": "2024-12-30" if movie_id == 32 else "2025-01-01",
                "genres": "Drama, Mystery", "runtime": "107 min", "posterUrl": search.POSTER_PREFIX + "/poster.jpg"}
        return ReadResourceResult(contents=[TextResourceContents(uri=uri, text=json.dumps(data))])

    session.read_resource.side_effect = resource
    cards = asyncio.run(search.matching_cards(session, plan, *plan.screenward_call()))
    session.call_tool.assert_awaited_once_with("advanced_search", {"language": "pl", "year": "2025", "minRating": "7.0"})
    assert session.read_resource.await_count == 3
    assert [card["id"] for card in cards] == [33]
    assert (cards[0]["poster"], cards[0]["runtime"], cards[0]["rating"]) == ("/poster.jpg", 107, 7.01)
    assert cards[0]["genres"] == ["Drama", "Mystery"]
    assert plan.labels() == ["Original language · PL", "2025", "TMDB > 7/10"]
    assert search.SearchPlan(min_rating=7).matches({**cards[0], "rating": 7})


def test_paid_model_is_rejected(monkeypatch):
    monkeypatch.setenv("OPENROUTER_MODEL", "example/paid-model")
    with pytest.raises(search.SearchError, match="OPENROUTER_MODEL") as error:
        asyncio.run(search.interpret("films", "fixture"))
    assert error.value.status == 503


def test_openrouter_rate_limit(monkeypatch):
    monkeypatch.delenv("OPENROUTER_MODEL", raising=False)
    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(lambda request: httpx.Response(429)))
    monkeypatch.setattr(search.httpx, "AsyncClient", lambda **kwargs: mock_client)
    with pytest.raises(search.SearchError, match="rate limit") as error:
        asyncio.run(search.interpret("films", "fixture"))
    assert error.value.status == 429


def test_empty_and_malformed_screenward_responses():
    plan = search.SearchPlan(title="Example")
    call = plan.screenward_call()
    assert call == ("search_movies", {"query": "Example"})
    session = AsyncMock()
    for text, is_error in [("Found 0 movies:\n\n", False), ("Unexpected reply", False), ("TMDB unavailable", True)]:
        session.call_tool.return_value = CallToolResult(content=[TextContent(type="text", text=text)], isError=is_error)
        if text.startswith("Found 0"):
            assert asyncio.run(search.matching_cards(session, plan, *call)) == []
        else:
            with pytest.raises(ValueError):
                asyncio.run(search.matching_cards(session, plan, *call))
    session.read_resource.assert_not_awaited()


def test_unsupported_criteria_are_reported():
    with pytest.raises(search.SearchError) as error:
        search.SearchPlan(unsupported=True).screenward_call()
    assert error.value.status == 422
