"""Shared fixtures: one local MCP server for the whole test run."""

import pytest

from mcp_fake_server import TOKEN, Holder, serve
from quoting.world.fake import FakeWorld
from quoting.world.mcp_world import McpWorld


@pytest.fixture(scope="session")
def mcp_server():
    holder = Holder()
    with serve(holder) as url:
        yield holder, url


@pytest.fixture
def connect(mcp_server):
    """connect(case) -> an McpWorld talking over HTTP to a fresh FakeWorld for that case."""
    holder, url = mcp_server
    opened = []

    def _connect(case: dict) -> McpWorld:
        holder.world = FakeWorld(case)
        world = McpWorld(url, headers={"Authorization": f"Bearer {TOKEN}"})
        opened.append(world)
        return world

    yield _connect
    for world in opened:
        world.close()
