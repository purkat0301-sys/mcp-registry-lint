import copy

import pytest

from mcp_registry_lint.rules import check

BASE = {
    "$schema": "https://static.modelcontextprotocol.io/schemas/2025-12-11/server.schema.json",
    "name": "io.github.acme/widget-mcp",
    "title": "Widget",
    "description": "Control widgets from your MCP client.",
    "version": "1.2.3",
    "repository": {"url": "https://github.com/acme/widget-mcp", "source": "github"},
    "packages": [
        {
            "registryType": "npm",
            "identifier": "@acme/widget-mcp",
            "version": "1.2.3",
            "runtimeHint": "npx",
            "transport": {"type": "stdio"},
            "environmentVariables": [{"name": "WIDGET_API_KEY", "isSecret": True, "isRequired": True}],
        }
    ],
    "remotes": [{"type": "streamable-http", "url": "https://mcp.acme.example/mcp"}],
}


@pytest.fixture
def doc():
    return copy.deepcopy(BASE)


def codes(issues, level=None):
    return {i.code for i in issues if level is None or i.level == level}


@pytest.fixture
def lint():
    def run(d):
        return check(d)

    return run
