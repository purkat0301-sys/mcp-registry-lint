import re

import pytest

from conftest import BASE, codes
from mcp_registry_lint.rules import check, host_is_public, looks_like_range


def test_base_document_is_clean(doc):
    assert check(doc) == []


@pytest.mark.parametrize("v", ["^1.2.3", "~1.2.3", ">=1.0.0", "<2", "=1.0.0", "1.x", "1.2.*", "1 - 2", "1.2 || 1.3", "X.1", " ^1.0.0 "])
def test_ranges_detected(v):
    assert looks_like_range(v)


@pytest.mark.parametrize("v", ["1.2.3", "1.0.0-beta.1", "2025.11.29", "v1.2.3", "1", "0.0.0+build5", "", "latest-ish", "abc"])
def test_specific_versions_not_ranges(v):
    assert not looks_like_range(v)


def test_server_version_range(doc):
    doc["version"] = "^1.0.0"
    assert "version-range" in codes(check(doc), "error")


def test_latest_reserved_for_server_and_package(doc):
    doc["version"] = "latest"
    doc["packages"][0]["version"] = "latest"
    found = [i for i in check(doc) if i.code == "version-reserved"]
    assert {i.path for i in found} == {"version", "packages[0].version"}


@pytest.mark.parametrize(
    "name,expect",
    [
        ("acme", True),
        ("a/b", True),  # one-character parts do not satisfy the registry pattern
        ("io.github.acme/widget", False),
        ("io.github.acme/a/b", True),
        ("my_org.thing/widget", True),
        ("io.github.acme/widget.", True),
        ("io.github.acme/_widget", True),
        ("/widget", True),
        ("com.example/server_name-1.0", False),
    ],
)
def test_name_formats(doc, name, expect):
    doc["name"] = name
    doc["repository"] = {"url": "https://github.com/x/y", "source": "github"}
    errs = {i.code for i in check(doc) if i.level == "error"}
    assert bool(errs & {"name-format", "name-length"}) == expect


def test_missing_required_fields(doc):
    for key in ("name", "description", "version"):
        d = dict(doc)
        del d[key]
        found = [i for i in check(d) if i.code == "required-missing"]
        assert [i.path for i in found] == [key]


def test_description_and_title_limits(doc):
    doc["description"] = "x" * 101
    doc["title"] = "t" * 101
    assert {"description-length", "title-length"} <= codes(check(doc), "error")
    doc["description"] = "x" * 100
    doc["title"] = "   "
    found = codes(check(doc), "error")
    assert "description-length" not in found and "title-blank" in found


def test_wrong_types_are_reported_not_crashes():
    for bad in ([], "x", 3, None, {"name": 5, "description": [], "version": {}, "packages": "no", "remotes": 7, "icons": "x", "repository": 1}):
        issues = check(bad)
        assert any(i.level == "error" for i in issues)


def test_schema_checks(doc):
    d = dict(doc)
    del d["$schema"]
    assert "schema-missing" in codes(check(d), "error")
    d["$schema"] = "https://example.com/schema.json"
    assert "schema-unparseable" in codes(check(d), "error")
    d["$schema"] = "https://static.modelcontextprotocol.io/schemas/2025-07-09/server.schema.json"
    assert "schema-deprecated" in codes(check(d), "warning")


@pytest.mark.parametrize(
    "repo,ok",
    [
        ({"url": "https://github.com/acme/widget", "source": "github"}, True),
        ({"url": "https://github.com/acme/widget/", "source": "github"}, True),
        ({"url": "https://github.com/acme/widget/tree/main", "source": "github"}, False),
        ({"url": "https://gitlab.com/g/sub/widget", "source": "gitlab"}, True),
        ({"url": "https://gitlab.com/g/w/-/tree/main", "source": "gitlab"}, False),
        ({"url": "https://github.com/acme/widget", "source": "gitlab"}, False),
        ({"url": "https://example.com/acme/widget", "source": "github"}, False),
        ({"url": "https://github.com/acme/widget", "source": "bitbucket"}, False),
    ],
)
def test_repository_urls(doc, repo, ok):
    doc["repository"] = repo
    doc["name"] = "io.github.acme/widget"
    assert ("repository-url-invalid" in codes(check(doc), "error")) != ok


def test_repository_missing_parts(doc):
    doc["repository"] = {"url": "https://github.com/acme/widget"}
    assert "required-missing" in codes(check(doc), "error")


@pytest.mark.parametrize("sub,ok", [("pkg/server", True), ("/pkg", False), ("pkg/", False), ("a/../b", False), ("a//b", False), ("a b", False), (".", False)])
def test_subfolder(doc, sub, ok):
    doc["repository"]["subfolder"] = sub
    assert ("subfolder-invalid" in codes(check(doc), "error")) != ok


def test_github_namespace_mismatch_is_a_warning(doc):
    doc["repository"]["url"] = "https://github.com/someone-else/widget-mcp"
    found = [i for i in check(doc) if i.code == "github-namespace-mismatch"]
    assert found and found[0].level == "warning" and found[0].group == "extra"


@pytest.mark.parametrize("url,ok", [("https://example.com/docs", True), ("http://example.com", False), ("example.com", False), ("https://example.com/a b", False)])
def test_website(doc, url, ok):
    doc["websiteUrl"] = url
    assert ("website-url-invalid" in codes(check(doc), "error")) != ok


def test_icons(doc):
    doc["icons"] = [
        {"src": "https://e.com/i.png", "mimeType": "image/png", "sizes": ["48x48", "any"], "theme": "dark"},
        {"src": "http://e.com/i.png"},
        {"src": "https://e.com/i.gif", "mimeType": "image/gif", "theme": "blue", "sizes": ["big"]},
        {"mimeType": "image/png"},
    ]
    found = [(i.path, i.code) for i in check(doc) if i.level == "error"]
    assert ("icons[0].src", "icon-invalid") not in found
    assert ("icons[1].src", "icon-invalid") in found
    assert {p for p, _ in found if p.startswith("icons[2]")} == {"icons[2].mimeType", "icons[2].theme", "icons[2].sizes"}
    assert ("icons[3].src", "required-missing") in found


@pytest.mark.parametrize(
    "url,ok",
    [
        ("https://mcp.acme.example/mcp", True),
        ("http://mcp.acme.example/mcp", False),
        ("https://localhost/mcp", False),
        ("https://foo.localhost/mcp", False),
        ("https://10.0.0.5/mcp", False),
        ("https://127.0.0.1/mcp", False),
        ("https://[::1]/mcp", False),
        ("https://169.254.169.254/x", False),
        ("https://8.8.8.8/mcp", True),
        ("https://svc.internal/mcp", False),
        ("https://printer.local/mcp", False),
        ("https://127-0-0-1.sslip.io/mcp", False),
        ("https://user:pw@example.com/mcp", False),
        ("https://example.com/mcp with space", False),
        ("ftp://example.com/mcp", False),
    ],
)
def test_remote_urls(doc, url, ok):
    doc["remotes"] = [{"type": "streamable-http", "url": url}]
    assert ("remote-url-invalid" in codes(check(doc), "error")) != ok


def test_remote_template_variables(doc):
    doc["remotes"] = [{"type": "sse", "url": "https://{tenant}.example.com/mcp", "variables": {"tenant": {"description": "x"}}}]
    assert check(doc) == []
    doc["remotes"][0]["url"] = "https://{region}.example.com/mcp"
    assert "remote-url-invalid" in codes(check(doc), "error")


def test_remote_type_and_url_required(doc):
    doc["remotes"] = [{"type": "stdio"}, {"type": "sse"}]
    found = codes(check(doc), "error")
    assert {"remote-type-invalid", "remote-url-required"} <= found


def test_transport_rules(doc):
    p = doc["packages"][0]
    p["transport"] = {"type": "stdio", "url": "https://x.example"}
    assert "stdio-transport-url" in codes(check(doc), "error")
    p["transport"] = {"type": "streamable-http"}
    assert "transport-url-required" in codes(check(doc), "error")
    p["transport"] = {"type": "pigeon"}
    assert "transport-type-invalid" in codes(check(doc), "error")
    p["transport"] = {"type": "streamable-http", "url": "http://localhost:{PORT}/mcp"}
    p["environmentVariables"].append({"name": "PORT", "default": "3000"})
    assert "transport-url-invalid" not in codes(check(doc), "error")
    p["transport"]["url"] = "http://localhost:{OTHER}/mcp"
    assert "transport-url-invalid" in codes(check(doc), "error")


def test_package_required_and_identifier_spaces(doc):
    doc["packages"][0].pop("identifier")
    doc["packages"].append({"registryType": "pypi", "identifier": "my pkg", "transport": {"type": "stdio"}})
    found = codes(check(doc), "error")
    assert {"required-missing", "package-identifier-spaces"} <= found


def test_publish_group_rules(doc):
    doc["packages"] = [
        {"registryType": "gem", "identifier": "x", "transport": {"type": "stdio"}},
        {"registryType": "npm", "identifier": "x", "registryBaseUrl": "https://evil.example", "transport": {"type": "stdio"}},
        {"registryType": "oci", "identifier": "registry.example.com/a/b:1", "transport": {"type": "stdio"}},
        {"registryType": "mcpb", "identifier": "https://example.com/a.zip", "transport": {"type": "stdio"}},
    ]
    found = [i for i in check(doc) if i.group == "publish"]
    assert {i.code for i in found} == {"registry-type-unsupported", "registry-base-url-mismatch", "oci-registry-unsupported", "mcpb-sha256-missing", "mcpb-host-unsupported", "mcpb-identifier-no-mcp"}


def test_oci_hosts(doc):
    for ident, ok in [("docker.io/a/b:1", True), ("a/b:1", True), ("ghcr.io/a/b:1", True), ("us-docker.pkg.dev/p/r/i:1", True), ("quay.io/a/b@sha256:abc", True), ("localhost:5000/a:1", False)]:
        doc["packages"] = [{"registryType": "oci", "identifier": ident, "transport": {"type": "stdio"}}]
        assert ("oci-registry-unsupported" in codes(check(doc))) != ok, ident


def test_mcpb_good(doc):
    doc["packages"] = [{"registryType": "mcpb", "identifier": "https://github.com/acme/widget-mcp/releases/download/v1/w.mcpb", "fileSha256": "a" * 64, "transport": {"type": "stdio"}}]
    assert check(doc) == []


def test_arguments(doc):
    doc["packages"][0]["packageArguments"] = [
        {"type": "positional"},
        {"type": "positional", "valueHint": "path"},
        {"type": "positional", "value": ""},
        {"type": "named"},
        {"type": "named", "name": "--dir <path>"},
        {"type": "named", "name": "--port", "value": "--port=1"},
        {"type": "named", "name": "--ok", "value": "1"},
        {"type": "flag", "name": "--x"},
    ]
    found = sorted((re.findall(r"\[(\d+)\]", i.path)[-1], i.code) for i in check(doc) if i.level == "error")
    assert found == sorted(
        [
            ("0", "positional-argument-value-required"),
            ("3", "named-argument-name-required"),
            ("4", "named-argument-name-invalid"),
            ("5", "argument-value-starts-with-name"),
            ("7", "argument-type-invalid"),
        ]
    )


def test_input_types_and_format(doc):
    doc["packages"][0]["environmentVariables"] = [{"name": "A", "isSecret": "yes", "format": "blob", "default": 5}]
    found = codes(check(doc), "error")
    assert {"wrong-type", "input-format"} <= found


def test_secret_checks(doc):
    doc["packages"][0]["environmentVariables"] = [
        {"name": "SERVICE_TOKEN"},
        {"name": "REGION"},
        {"name": "STRIPE_KEY", "default": "sk-" + "a" * 30},
    ]
    found = {(i.code, i.path) for i in check(doc)}
    assert ("secret-not-marked", "packages[0].environmentVariables[0]") in found
    assert ("secret-literal", "packages[0].environmentVariables[2].default") in found
    assert not any(p.endswith("[1]") for _, p in found)


def test_runtime_hint_and_unknown_keys(doc):
    doc["packages"][0]["runtimeHint"] = "node"
    doc["descripton"] = "typo"
    found = {i.code: i for i in check(doc)}
    assert found["runtime-hint-mismatch"].level == "warning"
    assert "did you mean 'description'" in found["unknown-key"].message


def test_no_install_path_and_duplicates(doc):
    d = dict(doc)
    d.pop("packages")
    d.pop("remotes")
    assert "no-install-path" in codes(check(d))
    doc["packages"].append(dict(doc["packages"][0]))
    assert "duplicate-package" in codes(check(doc))


def test_sizes(doc):
    doc["packages"][0]["environmentVariables"][0]["description"] = "x" * 5000
    assert "string-too-large" in codes(check(doc), "error")
    doc["packages"][0]["environmentVariables"][0]["description"] = "x" * (130 * 1024)
    assert "submission-too-large" in codes(check(doc), "error")


def test_meta_too_large(doc):
    doc["_meta"] = {"io.modelcontextprotocol.registry/publisher-provided": {"blob": "y" * 5000}}
    assert "meta-too-large" in codes(check(doc), "error")


@pytest.mark.parametrize("host,pub", [("example.com", True), ("8.8.8.8", True), ("192.168.1.1", False), ("100.64.0.1", False), ("fc00::1", False), ("a.b.home.arpa", False), ("lvh.me", False), ("localtest.me", False), ("", False)])
def test_host_is_public(host, pub):
    assert host_is_public(host) == pub


def test_check_never_mutates_input(doc):
    import copy

    before = copy.deepcopy(doc)
    check(doc)
    assert doc == before == BASE


def test_unhashable_package_fields_do_not_crash(doc):
    doc["packages"] = [{"registryType": [], "identifier": {}, "version": ["x"], "transport": {"type": "stdio"}}] * 2
    assert "wrong-type" in codes(check(doc), "error")


def test_null_means_not_set(doc):
    doc["remotes"] = None
    doc["title"] = None
    doc["websiteUrl"] = None
    doc["packages"][0]["environmentVariables"] = [None]
    doc["packages"][0]["packageArguments"] = [None]
    doc["packages"][0]["version"] = None
    assert [i for i in check(doc) if i.level == "error"] == []


def test_variables_choices_meta_and_url_types(doc):
    doc["remotes"] = [{"type": "sse", "url": "https://{a}.example.com/x", "variables": {"a": {"isRequired": [1], "choices": [{}]}}}]
    doc["_meta"] = "x"
    doc["packages"][0]["transport"] = {"type": "streamable-http", "url": 5}
    found = [(i.code, i.path) for i in check(doc) if i.level == "error"]
    assert ("wrong-type", "remotes[0].variables.a.isRequired") in found
    assert ("wrong-type", "remotes[0].variables.a.choices") in found
    assert ("wrong-type", "_meta") in found
    assert ("wrong-type", "packages[0].transport.url") in found


def test_null_list_items_for_packages_and_remotes_are_empty_entries(doc):
    doc["packages"] = [None]
    doc["remotes"] = [None]
    found = codes(check(doc), "error")
    assert {"required-missing", "remote-type-invalid"} <= found


def test_null_icon_fields_are_not_set(doc):
    doc["icons"] = [{"src": "https://e.com/i.png", "mimeType": None, "theme": None}]
    assert check(doc) == []


def test_empty_icon_mime_type_is_an_error(doc):
    doc["icons"] = [{"src": "https://e.com/i.png", "mimeType": ""}]
    assert "icon-invalid" in codes(check(doc), "error")
