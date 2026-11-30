"""Rules for files that name an older schema version.

The expected verdicts below are the labels `mcp-publisher validate` 1.8.21 gave these exact
documents on 2026-11-30 (built from examples/good/server.json); they were not written by hand.
"""
import copy
import json
from pathlib import Path

import pytest

from mcp_registry_lint.rules import CURRENT_SCHEMA, SCHEMA_VERSIONS, check

GOOD = json.loads((Path(__file__).resolve().parents[1] / "examples" / "good" / "server.json").read_text())

ORACLE = {
    ("2025-07-09", "as-is"): "invalid",
    ("2025-07-09", "no-package-version"): "invalid",
    ("2025-07-09", "remote-only"): "valid",
    ("2025-09-16", "as-is"): "valid",
    ("2025-09-16", "no-package-version"): "invalid",
    ("2025-09-29", "as-is"): "valid",
    ("2025-09-29", "no-package-version"): "invalid",
    ("2025-10-11", "as-is"): "valid",
    ("2025-10-11", "no-package-version"): "valid",
    ("2025-10-17", "as-is"): "valid",
    ("2025-10-17", "no-package-version"): "valid",
    ("draft", "as-is"): "invalid",
    ("draft", "no-package-version"): "invalid",
}


def variant(version, name):
    d = copy.deepcopy(GOOD)
    d["$schema"] = f"https://static.modelcontextprotocol.io/schemas/{version}/server.schema.json"
    if name == "no-package-version":
        d["packages"][0].pop("version")
    if name == "remote-only":
        d.pop("packages")
        d["remotes"] = [{"type": "streamable-http", "url": "https://mcp.example.com/mcp"}]
    return d


def verdict(doc):
    return "invalid" if any(i.level == "error" and i.group == "validate" for i in check(doc)) else "valid"


@pytest.mark.parametrize("version,name", sorted(ORACLE))
def test_matches_oracle_labels(version, name):
    assert verdict(variant(version, name)) == ORACLE[(version, name)]


def test_codes_and_messages():
    codes = lambda d: {i.code for i in check(d)}
    assert "schema-legacy-packages" in codes(variant("2025-07-09", "as-is"))
    assert "package-version-required" in codes(variant("2025-09-29", "no-package-version"))
    assert "schema-version-unknown" in codes(variant("draft", "as-is"))
    assert "schema-version-unknown" in codes(variant("2025-01-01", "as-is"))
    assert "schema-deprecated" in codes(variant("2025-10-17", "as-is"))
    assert not {"schema-deprecated", "schema-version-unknown"} & codes(variant(CURRENT_SCHEMA, "as-is"))


def test_fields_newer_than_the_schema_are_info_only():
    d = variant("2025-09-29", "as-is")  # GOOD has a title
    d["icons"] = [{"src": "https://example.com/i.png", "mimeType": "image/png"}]
    d["packages"][0]["environmentVariables"][0]["placeholder"] = "token"
    newer = [i for i in check(d) if i.code == "field-newer-than-schema"]
    assert {i.path for i in newer} == {"title", "icons", "packages[0].environmentVariables[0].placeholder"}
    assert all(i.level == "info" and i.group == "extra" for i in newer)
    r = variant("2025-10-17", "remote-only")
    r["remotes"][0]["url"] = "https://{tenant}.example.com/mcp"
    r["remotes"][0]["variables"] = {"tenant": {"description": "Tenant", "isRequired": True}}
    assert [i.path for i in check(r) if i.code == "field-newer-than-schema"] == ["remotes[0].variables"]
    assert not [i for i in check(variant("2025-10-11", "as-is")) if i.code == "field-newer-than-schema"]


def test_versions_are_ordered_and_current_is_last():
    assert list(SCHEMA_VERSIONS) == sorted(SCHEMA_VERSIONS) and SCHEMA_VERSIONS[-1] == CURRENT_SCHEMA
