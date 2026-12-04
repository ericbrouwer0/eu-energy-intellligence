import os
import sys

import pytest
from fastapi.testclient import TestClient
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from gridlens.analytics.queries import Analytics, Query
from gridlens.mcp.server import create_mcp
from gridlens.web.app import create_app


@pytest.mark.parametrize(
    "kwargs",
    [
        {"dataset": "raw.responses"},
        {"markets": ["DE-LU' OR 1=1 --"]},
        {"granularity": "day'); DROP TABLE core.observations;--"},
        {"limit": 5001},
        {"start": "2020-01-01", "end": "2026-01-01"},
        {"sql": "SELECT * FROM raw.responses"},
        {"markets": ["DE-LU", "DE-LU"]},
        {"dataset": "generation", "markets": ["DE-LU"]},
    ],
)
def test_unsafe_inputs(kwargs):
    with pytest.raises(ValueError):
        Query(**kwargs)


def test_auth_and_routes(settings):
    with TestClient(create_app(settings)) as client:
        assert client.get("/health").status_code == 200
        assert client.get("/ready").status_code == 200
        assert client.get("/").status_code == 200
        assert client.get("/api/datasets").status_code == 200
        assert client.post("/api/query", json={"dataset": "raw.responses"}).status_code == 422
        assert client.post("/mcp/").status_code == 401
        assert (
            client.get("/api/datasets", headers={"Origin": "https://evil.test"}).status_code == 403
        )
        assert client.get("/health", headers={"Host": "evil.test"}).status_code == 400
        response = client.post(
            "/mcp/",
            headers={
                "Authorization": "Bearer test-secret",
                "Accept": "application/json, text/event-stream",
            },
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-03-26",
                    "capabilities": {},
                    "clientInfo": {"name": "test", "version": "1"},
                },
            },
        )
        assert response.status_code == 200
        assert response.json()["result"]["serverInfo"]["name"] == "GridLens"


def test_timeout_interrupts_query(settings):
    settings.query_timeout = 0.01
    with pytest.raises(ValueError):
        Analytics(settings)._read("SELECT sum(sin(i)) FROM range(1000000000) t(i)")


def test_external_access_disabled(settings):
    with pytest.raises(ValueError):
        Analytics(settings)._read("SELECT * FROM read_csv('/etc/passwd')")


def test_server_row_limit(settings):
    settings.max_rows = 2
    with pytest.raises(ValueError):
        Analytics(settings).query(Query(limit=3))


async def test_mcp_tool_schemas(settings):
    tools = await create_mcp(settings).list_tools()
    assert len(tools) == 7
    query = next(t for t in tools if t.name == "query_energy_data")
    assert "query" in query.inputSchema["properties"]


async def test_official_mcp_client_stdio(settings):
    env = {**os.environ, "GRIDLENS_DATA_DIR": str(settings.data_dir)}
    server = StdioServerParameters(
        command=sys.executable,
        args=["-c", "from gridlens.cli import main; main()", "mcp", "--transport", "stdio"],
        env=env,
    )
    async with stdio_client(server) as (read, write):
        async with ClientSession(read, write) as client:
            await client.initialize()
            tools = await client.list_tools()
            assert len(tools.tools) == 7
            result = await client.call_tool(
                "query_energy_data",
                {"query": {"start": "2026-01-01", "end": "2026-01-01", "granularity": "total"}},
            )
            assert not result.isError
            assert result.structuredContent["rows"][0]["negative_hours"] == 1


def test_concurrent_queries_keep_utc(settings):
    from concurrent.futures import ThreadPoolExecutor

    service = Analytics(settings)
    q = Query(start="2026-01-01", end="2026-01-01", granularity="hour")
    with ThreadPoolExecutor(4) as executor:
        results = list(executor.map(lambda _: service.query(q), range(8)))
    assert all(r["rows"] == results[0]["rows"] for r in results)
    assert results[0]["rows"][0]["bucket"].utcoffset().total_seconds() == 0


async def test_official_mcp_client_http(settings):
    import httpx
    from mcp.client.streamable_http import streamable_http_client

    app = create_app(settings)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), headers={"Authorization": "Bearer test-secret"}
        ) as http:
            async with streamable_http_client("http://localhost/mcp/", http_client=http) as (
                read,
                write,
                _,
            ):
                async with ClientSession(read, write) as client:
                    await client.initialize()
                    assert len((await client.list_tools()).tools) == 7
                    result = await client.call_tool("get_data_freshness", {})
                    assert not result.isError
                    assert result.structuredContent["synthetic"] is True
