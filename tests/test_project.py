import json

import pytest

from conftest import codes
from mcp_registry_lint.project import check_project, find_token

NAME = "io.github.acme/widget-mcp"


def doc_for(t, **extra):
    pkg = {"registryType": t, "identifier": "x", "transport": {"type": "stdio"}, **extra}
    return {"name": NAME, "packages": [pkg]}


@pytest.mark.parametrize(
    "text,found,glued",
    [
        (f"mcp-name: {NAME}", True, ""),
        (f"mcp-name: {NAME}\nmore", True, ""),
        (f"<!-- mcp-name: {NAME} -->", True, ""),
        (f"<!-- mcp-name: {NAME}-->", True, ""),
        (f"<!-- mcp-name: {NAME}--!>", True, ""),
        (f"mcp-name: {NAME}-pro", False, "-"),
        (f"mcp-name: {NAME}x", False, "x"),
        (f"mcp-name: {NAME}-pro\nmcp-name: {NAME}\n", True, ""),
        (f"mcp-name:{NAME}", False, ""),
        ("nothing here", False, ""),
    ],
)
def test_find_token(text, found, glued):
    assert find_token(text, NAME) == (found, glued)


def test_npm_mcpname(tmp_path):
    d = doc_for("npm", identifier="@acme/w", version="1.0.0")
    assert codes(check_project(d, tmp_path)) == {"own-npm-package-json-missing"}
    (tmp_path / "package.json").write_text("{bad")
    assert codes(check_project(d, tmp_path)) == {"own-npm-package-json-invalid"}
    (tmp_path / "package.json").write_text(json.dumps({"name": "@acme/w", "version": "1.0.0"}))
    assert codes(check_project(d, tmp_path)) == {"own-npm-mcpname-missing"}
    (tmp_path / "package.json").write_text(json.dumps({"name": "@acme/w", "version": "1.0.0", "mcpName": "io.github.acme/other"}))
    assert codes(check_project(d, tmp_path)) == {"own-npm-mcpname-mismatch"}
    (tmp_path / "package.json").write_text(json.dumps({"name": "@acme/w", "version": "1.0.0", "mcpName": NAME}))
    assert check_project(d, tmp_path) == []
    (tmp_path / "package.json").write_text(json.dumps({"name": "@acme/other", "version": "2.0.0", "mcpName": NAME}))
    assert codes(check_project(d, tmp_path)) == {"own-npm-name-mismatch", "own-npm-version-mismatch"}


@pytest.mark.parametrize("t", ["pypi", "nuget"])
def test_readme_token(tmp_path, t):
    d = doc_for(t)
    assert codes(check_project(d, tmp_path)) == {"own-readme-missing"}
    (tmp_path / "README.md").write_text("# Widget\n")
    assert codes(check_project(d, tmp_path)) == {"own-token-missing"}
    (tmp_path / "README.md").write_text(f"# Widget\nmcp-name: {NAME}-pro\n")
    assert codes(check_project(d, tmp_path)) == {"own-token-glued"}
    (tmp_path / "README.md").write_text(f"# Widget\n<!-- mcp-name: {NAME} -->\n")
    assert check_project(d, tmp_path) == []


def test_cargo_needs_visible_token(tmp_path):
    d = doc_for("cargo")
    (tmp_path / "README.md").write_text(f"<!-- mcp-name: {NAME} -->\n")
    assert codes(check_project(d, tmp_path)) == {"own-token-hidden"}
    (tmp_path / "README.md").write_text(f"mcp-name: {NAME}\n")
    assert check_project(d, tmp_path) == []


def test_pyproject_readme_path(tmp_path):
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "w"\nreadme = "docs/PKG.md"\n')
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "PKG.md").write_text(f"mcp-name: {NAME}\n")
    (tmp_path / "README.md").write_text("no token\n")
    assert check_project(doc_for("pypi"), tmp_path) == []


def test_oci_label(tmp_path):
    d = doc_for("oci")
    assert codes(check_project(d, tmp_path)) == {"own-oci-dockerfile-missing"}
    (tmp_path / "Dockerfile").write_text("FROM scratch\n")
    assert codes(check_project(d, tmp_path)) == {"own-oci-label-missing"}
    (tmp_path / "Dockerfile").write_text('FROM scratch\nLABEL io.modelcontextprotocol.server.name="io.github.acme/other"\n')
    assert codes(check_project(d, tmp_path)) == {"own-oci-label-mismatch"}
    (tmp_path / "Dockerfile").write_text(f'FROM scratch\nLABEL org.opencontainers.image.title=w \\\n      io.modelcontextprotocol.server.name="{NAME}"\n')
    assert check_project(d, tmp_path) == []


def test_subfolder_is_used(tmp_path):
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "package.json").write_text(json.dumps({"mcpName": NAME}))
    d = doc_for("npm")
    d["repository"] = {"url": "https://github.com/acme/w", "source": "github", "subfolder": "pkg"}
    assert check_project(d, tmp_path) == []


def test_findings_are_publish_group(tmp_path):
    assert all(i.group == "publish" for i in check_project(doc_for("pypi"), tmp_path))


def test_non_dict_inputs_are_ignored(tmp_path):
    assert check_project([], tmp_path) == []
    assert check_project({"name": NAME, "packages": ["x", 5]}, tmp_path) == []
