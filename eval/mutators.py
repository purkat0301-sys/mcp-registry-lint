"""Mechanical mutations of a valid server.json. The expected verdict is NOT
decided here: the official validator labels each mutated document."""

from __future__ import annotations

import copy
from typing import Callable

Doc = dict


def _pkg(d: Doc) -> dict | None:
    pk = d.get("packages")
    return pk[0] if isinstance(pk, list) and pk and isinstance(pk[0], dict) else None


def _set(path: str, value):
    def f(d: Doc):
        d = copy.deepcopy(d)
        d[path] = value
        return d
    return f


def _drop(key: str):
    def f(d: Doc):
        if key not in d:
            return None
        d = copy.deepcopy(d)
        del d[key]
        return d
    return f


def _with_pkg(fn):
    def f(d: Doc):
        if _pkg(d) is None:
            return None
        d = copy.deepcopy(d)
        fn(d["packages"][0])
        return d
    return f


def _with_remote(fn):
    def f(d: Doc):
        d = copy.deepcopy(d)
        d.setdefault("remotes", [])
        if not d["remotes"]:
            d["remotes"].append({"type": "streamable-http", "url": "https://mcp.example.com/mcp"})
        fn(d["remotes"][0])
        return d
    return f


def _name(fn):
    def f(d: Doc):
        d = copy.deepcopy(d)
        d["name"] = fn(d["name"])
        return d
    return f


def _version(prefix: str = "", value: str | None = None):
    def f(d: Doc):
        d = copy.deepcopy(d)
        d["version"] = value if value is not None else prefix + str(d.get("version", "1.0.0"))
        return d
    return f


def _add_args(items):
    def fn(p):
        p.setdefault("packageArguments", []).extend(items)
    return _with_pkg(fn)


def _icons(icons):
    def f(d: Doc):
        d = copy.deepcopy(d)
        d["icons"] = icons
        return d
    return f


def _repo(**kw):
    def f(d: Doc):
        d = copy.deepcopy(d)
        repo = d.get("repository") if isinstance(d.get("repository"), dict) and d["repository"] else {"url": "https://github.com/acme/widget", "source": "github"}
        repo.update(kw)
        d["repository"] = repo
        return d
    return f


# (name, mutator). Mutators return None when they do not apply to a document.
INVALIDATING: list[tuple[str, Callable[[Doc], Doc | None]]] = [
    ("version-caret-range", _version("^")),
    ("version-wildcard", _version(value="1.x")),
    ("version-latest-server", _version(value="latest")),
    ("package-version-latest", _with_pkg(lambda p: p.__setitem__("version", "latest"))),
    ("package-version-tilde", _with_pkg(lambda p: p.__setitem__("version", "~1.2.3"))),
    ("name-no-slash", _name(lambda n: n.replace("/", "-"))),
    ("name-two-slashes", _name(lambda n: n + "/extra")),
    ("name-underscore-namespace", _name(lambda n: "my_org." + n)),
    ("name-trailing-dot", _name(lambda n: n + ".")),
    ("description-empty", _set("description", "")),
    ("description-101-chars", _set("description", "x" * 101)),
    ("drop-description", _drop("description")),
    ("drop-name", _drop("name")),
    ("drop-version", _drop("version")),
    ("drop-schema", _drop("$schema")),
    ("repo-url-not-github", _repo(url="https://example.com/acme/widget")),
    ("repo-source-unknown", _repo(source="bitbucket")),
    ("repo-subfolder-absolute", _repo(subfolder="/pkg")),
    ("repo-subfolder-dotdot", _repo(subfolder="a/../b")),
    ("website-http", _set("websiteUrl", "http://example.com")),
    ("website-relative", _set("websiteUrl", "example.com/docs")),
    ("icon-http", _icons([{"src": "http://example.com/i.png"}])),
    ("icon-bad-mime", _icons([{"src": "https://example.com/i.png", "mimeType": "image/gif"}])),
    ("remote-http", _with_remote(lambda r: r.__setitem__("url", "http://mcp.example.com/mcp"))),
    ("remote-localhost", _with_remote(lambda r: r.__setitem__("url", "https://localhost/mcp"))),
    ("remote-private-ip", _with_remote(lambda r: r.__setitem__("url", "https://10.0.0.5/mcp"))),
    ("remote-bad-type", _with_remote(lambda r: r.__setitem__("type", "websocket"))),
    ("remote-undefined-template", _with_remote(lambda r: r.__setitem__("url", "https://{tenant}.example.com/mcp"))),
    ("package-drop-identifier", _with_pkg(lambda p: p.pop("identifier", None))),
    ("package-bad-transport-type", _with_pkg(lambda p: p.__setitem__("transport", {"type": "carrier-pigeon"}))),
    ("package-stdio-with-url", _with_pkg(lambda p: p.__setitem__("transport", {"type": "stdio", "url": "https://example.com"}))),
    ("package-http-without-url", _with_pkg(lambda p: p.__setitem__("transport", {"type": "streamable-http"}))),
    ("package-bad-sha256", _with_pkg(lambda p: p.__setitem__("fileSha256", "XYZ"))),
    ("arg-positional-empty", _add_args([{"type": "positional"}])),
    ("arg-named-space-in-name", _add_args([{"type": "named", "name": "--dir <path>"}])),
    ("arg-named-no-name", _add_args([{"type": "named"}])),
    ("arg-value-starts-with-name", _add_args([{"type": "named", "name": "--port", "value": "--port=80"}])),
    ("arg-bad-type", _add_args([{"type": "flag", "name": "--x"}])),
    ("title-blank", _set("title", "   ")),
    ("name-wrong-type", _set("name", 5)),
    ("env-var-not-object", _with_pkg(lambda p: p.__setitem__("environmentVariables", ["TOKEN"]))),
]

# Changes that should stay valid: a false-positive check.
BENIGN: list[tuple[str, Callable[[Doc], Doc | None]]] = [
    ("identity", lambda d: copy.deepcopy(d)),
    ("description-valid-text", _set("description", "A short, valid description of the server.")),
    ("add-title", _set("title", "Example Server")),
    ("add-https-icon", _icons([{"src": "https://example.com/icon.png", "mimeType": "image/png", "sizes": ["48x48"]}])),
    ("add-https-website", _set("websiteUrl", "https://example.com/docs")),
    ("add-secret-env", _with_pkg(lambda p: p.setdefault("environmentVariables", []).append({"name": "API_TOKEN", "isSecret": True, "isRequired": True}))),
    ("add-https-remote", _with_remote(lambda r: None)),
    ("version-prerelease", _version(value="1.0.0-beta.1")),
    ("named-arg-ok", _add_args([{"type": "named", "name": "--port", "value": "8080"}])),
    ("positional-with-hint", _add_args([{"type": "positional", "valueHint": "path"}])),
    ("subfolder-ok", _repo(subfolder="packages/server")),
    ("typo-unknown-key", _set("descripton", "typo key the validator ignores")),
]
