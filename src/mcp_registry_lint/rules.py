"""Rules for MCP registry server.json manifests.

Every rule has a code. Rules are grouped by where the registry applies them:

  validate  what `mcp-publisher validate` reports (schema and semantic checks)
  publish   rules enforced when publishing (registry types, base URLs, ...)
  extra     checks of our own that the registry does not make

The groups matter for honesty: the agreement measurement in eval/ only
compares the `validate` group with the official validator.
"""

from __future__ import annotations

import difflib
import ipaddress
import json
import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

CURRENT_SCHEMA = "2025-12-11"
# Released schema versions, oldest first. Facts per version come from the registry's
# docs/reference/server-json/CHANGELOG.md; the behaviour of each was checked with
# `mcp-publisher validate` (see docs/EVAL.md). Nothing is copied from the schema files.
SCHEMA_VERSIONS = ("2025-07-09", "2025-09-16", "2025-09-29", "2025-10-11", "2025-10-17", "2025-12-11")
# fields that first appeared in a version: (object kind, key) -> version
INTRODUCED = {
    ("server", "title"): "2025-10-11",
    ("server", "icons"): "2025-10-11",
    ("input", "placeholder"): "2025-10-11",
    ("remote", "variables"): "2025-12-11",
}
MAX_SERVER_BYTES = 128 * 1024
MAX_STRING_BYTES = 4 * 1024

LEVELS = {"error": 0, "warning": 1, "info": 2}

NAMESPACE_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9.-]*[a-zA-Z0-9]$")
NAMEPART_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]*[a-zA-Z0-9]$")
SCHEMA_VERSION_RE = re.compile(r"/schemas/([A-Za-z0-9_~.-]+)/server\.schema\.json")
GITHUB_RE = re.compile(r"^https?://(www\.)?github\.com/[\w.-]+/[\w.-]+/?$")
GITLAB_RE = re.compile(r"^https?://(www\.)?gitlab\.com/[\w.-]+(/[\w.-]+)+/?$")
SHA256_RE = re.compile(r"^[a-f0-9]{64}$")
SIZE_RE = re.compile(r"^(\d+x\d+|any)$")
TEMPLATE_RE = re.compile(r"\{([^}]+)\}")
SCHEMA_URL_PATTERN = re.compile(r"^(https?://[^\s]+|\{[a-zA-Z_][a-zA-Z0-9_]*\}[^\s]*)$")

_VER = r"v?\d+(?:\.\d+){0,3}(?:-[0-9A-Za-z.-]+)?"
RANGE_RES = [
    re.compile(rf"^\s*(?:\^|~|>=|<=|>|<|=)\s*{_VER}\s*$"),
    re.compile(rf"^\s*{_VER}\s-\s*{_VER}\s*$"),
    re.compile(rf"^\s*(?:{_VER}\s*)(?:\|\|\s*{_VER}\s*)+$"),
]
WILDCARD_RE = re.compile(r"^\s*(?:v?\d+|x|X|\*)(?:\.(?:\d+|x|X|\*)){1,2}(?:-[0-9A-Za-z.-]+)?\s*$")

REGISTRY_TYPES = {"npm", "pypi", "nuget", "oci", "mcpb", "cargo"}
BASE_URLS = {
    "npm": "https://registry.npmjs.org",
    "pypi": "https://pypi.org",
    "nuget": "https://api.nuget.org/v3/index.json",
    "cargo": "https://crates.io",
}
RUNTIME_HINTS = {"npm": "npx", "pypi": "uvx", "oci": "docker", "nuget": "dnx"}
OCI_HOSTS = {"docker.io", "registry-1.docker.io", "index.docker.io", "ghcr.io", "quay.io", "mcr.microsoft.com"}
OCI_SUFFIXES = (".pkg.dev", ".azurecr.io")
MCPB_HOSTS = {"github.com", "www.github.com", "gitlab.com", "www.gitlab.com"}

BLOCKED_SUFFIXES = ("localhost", "internal", "local", "home.arpa", "localtest.me", "lvh.me", "vcap.me")
WILDCARD_IP_DOMAINS = ("nip.io", "sslip.io", "xip.io", "traefik.me")

SECRET_NAME_RE = re.compile(r"(?i)(?:^|[_-])(?:api[_-]?key|token|secret|password|passwd|pwd|credential|auth|bearer)s?(?:$|[_-])|apikey|accesskey")
SECRET_VALUE_RES = [
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{40,}\b"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{24,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
]

KNOWN_KEYS = {
    "server": {"$schema", "_meta", "description", "icons", "name", "packages", "remotes", "repository", "title", "version", "websiteUrl"},
    "package": {"environmentVariables", "fileSha256", "identifier", "packageArguments", "registryBaseUrl", "registryType", "runtimeArguments", "runtimeHint", "transport", "version"},
    "transport": {"headers", "type", "url", "variables"},
    "repository": {"id", "source", "subfolder", "url"},
    "icon": {"mimeType", "sizes", "src", "theme"},
    "argument": {"choices", "default", "description", "format", "isRepeated", "isRequired", "isSecret", "name", "placeholder", "type", "value", "valueHint", "variables"},
    "kv": {"choices", "default", "description", "format", "isRequired", "isSecret", "name", "placeholder", "value", "variables"},
}


@dataclass(frozen=True)
class Issue:
    code: str
    level: str
    path: str
    message: str
    group: str = "validate"


class Checker:
    def __init__(self) -> None:
        self.issues: list[Issue] = []

    def add(self, code: str, level: str, path: str, msg: str, group: str = "validate") -> None:
        self.issues.append(Issue(code, level, path or "$", msg, group))


def looks_like_range(v: str) -> bool:
    t = v.strip()
    if not t:
        return False
    if any(r.match(t) for r in RANGE_RES):
        return True
    return bool(WILDCARD_RE.match(t)) and any(c in t for c in "xX*")


def _placeholder_url(url: str) -> str:
    fixed = {"{host}": "example.com", "{port}": "8080", "{path}": "api", "{protocol}": "http", "{scheme}": "http"}
    for k, v in fixed.items():
        url = url.replace(k, v)
    url = re.sub(r":(\{[^}]+\})(/|$)", r":8080\2", url)
    return TEMPLATE_RE.sub("placeholder", url)


def basic_url_ok(url: str) -> bool:
    try:
        parts = urlsplit(_placeholder_url(url))
        parts.port  # noqa: B018 - raises ValueError on a bad port
    except ValueError:
        return False
    return parts.scheme in ("http", "https") and bool(parts.netloc) and bool(parts.hostname or parts.netloc)


def host_is_public(host: str) -> bool:
    host = host.strip("[]").lower().rstrip(".")
    if not host:
        return False
    try:
        return ipaddress.ip_address(host).is_global
    except ValueError:
        pass
    for suf in BLOCKED_SUFFIXES:
        if host == suf or host.endswith("." + suf):
            return False
    for dom in WILDCARD_IP_DOMAINS:
        if host.endswith("." + dom):
            label = host[: -len(dom) - 1]
            for cand in (label.replace("-", "."), label.split(".")[-1].replace("-", ".")):
                m = re.search(r"(\d{1,3}(?:\.\d{1,3}){3})$", cand)
                if m:
                    try:
                        if not ipaddress.ip_address(m.group(1)).is_global:
                            return False
                    except ValueError:
                        pass
    return True


def remote_url_ok(url: str) -> bool:
    if not basic_url_ok(url):
        return False
    try:
        parts = urlsplit(_placeholder_url(url))
    except ValueError:
        return False
    if parts.scheme != "https" or "\\" in parts.netloc or "@" in parts.netloc:
        return False
    return host_is_public(parts.hostname or "")


def templated_ok(url: str, available: set[str]) -> bool:
    if not basic_url_ok(url):
        return False
    return all(v in available for v in TEMPLATE_RE.findall(url))


def _is_str(v: Any) -> bool:
    return isinstance(v, str)


def _type_name(v: Any) -> str:
    return {dict: "object", list: "array", str: "string", bool: "boolean", int: "number", float: "number", type(None): "null"}.get(type(v), type(v).__name__)


def check_type(c: Checker, obj: dict, key: str, kind: type | tuple, path: str, label: str) -> Any:
    if key not in obj:
        return None
    val = obj[key]
    if val is None:  # JSON null means "not set" to the registry
        return None
    ok = isinstance(val, kind) and not (kind is not bool and isinstance(val, bool) and kind in (int, (int, float)))
    if not ok:
        c.add("wrong-type", "error", f"{path}.{key}" if path else key, f"{key} must be {label}, got {_type_name(val)}")
        return None
    return val


def require(c: Checker, obj: dict, key: str, path: str) -> bool:
    val = obj.get(key)
    if key not in obj or val is None or val == "":
        c.add("required-missing", "error", f"{path}.{key}" if path else key, f"{key} is required")
        return False
    return True


def unknown_keys(c: Checker, obj: dict, kind: str, path: str) -> None:
    known = KNOWN_KEYS[kind]
    for k in obj:
        if k in known:
            continue
        near = difflib.get_close_matches(k, known, n=1, cutoff=0.75)
        hint = f" (did you mean '{near[0]}'?)" if near else ""
        c.add("unknown-key", "warning", f"{path}.{k}" if path else k, f"unknown key '{k}'{hint}", "extra")


def check_name(c: Checker, name: str) -> None:
    if "/" not in name:
        c.add("name-format", "error", "name", "name must look like 'reverse.dns.namespace/server-name'")
        return
    if name.count("/") > 1:
        c.add("name-format", "error", "name", "name cannot contain more than one slash")
        return
    ns, part = name.split("/")
    if not ns or not part:
        c.add("name-format", "error", "name", "both the namespace and the server part must be non-empty")
        return
    if len(name) < 3 or len(name) > 200:
        c.add("name-length", "error", "name", f"name must be 3-200 characters (is {len(name)})")
    if not NAMESPACE_RE.match(ns):
        c.add("name-format", "error", "name", f"namespace '{ns}' must start and end with a letter or digit and contain only letters, digits, dots and hyphens")
    elif not NAMEPART_RE.match(part):
        c.add("name-format", "error", "name", f"server part '{part}' must start and end with a letter or digit and contain only letters, digits, dots, underscores and hyphens")


def check_version(c: Checker, version: str, path: str, package: bool) -> None:
    if len(version) > 255:
        c.add("version-length", "error", path, "version is longer than 255 characters")
    if version == "latest":
        c.add("version-reserved", "error", path, "'latest' is reserved and cannot be used as a version")
    elif looks_like_range(version):
        c.add("version-range", "error", path, f"version must be a specific version, not a range: {version!r}")


def check_repository(c: Checker, repo: Any, name: str) -> None:
    if not isinstance(repo, dict):
        c.add("wrong-type", "error", "repository", f"repository must be an object, got {_type_name(repo)}")
        return
    unknown_keys(c, repo, "repository", "repository")
    for k in ("url", "source", "id", "subfolder"):
        check_type(c, repo, k, str, "repository", "a string")
    ok = True
    for k in ("url", "source"):
        if not repo.get(k):
            ok = False
            c.add("required-missing", "error", f"repository.{k}", f"repository.{k} is required when repository is given")
    if ok and _is_str(repo.get("url")) and _is_str(repo.get("source")):
        url, src = repo["url"], repo["source"]
        valid = (src == "github" and GITHUB_RE.match(url)) or (src == "gitlab" and GITLAB_RE.match(url) and "/-/" not in url + "/")
        if not valid:
            c.add("repository-url-invalid", "error", "repository.url", f"not a valid {src!r} repository URL: {url} (source must be github or gitlab and the URL a plain repo URL)")
        elif src == "github" and name.lower().startswith("io.github."):
            owner = url.split("github.com/", 1)[1].split("/")[0].lower()
            ns_owner = name.split("/")[0][len("io.github."):].lower()
            if owner != ns_owner:
                c.add("github-namespace-mismatch", "warning", "name", f"name namespace io.github.{ns_owner} does not match the repository owner '{owner}'; publishing under io.github.* requires logging in as that GitHub user", "extra")
    sub = repo.get("subfolder")
    if _is_str(sub) and sub:
        bad = sub.startswith("/") or sub.endswith("/") or not re.match(r"^[a-zA-Z0-9\-_./]+$", sub) or any(s in ("", ".", "..") for s in sub.split("/"))
        if bad:
            c.add("subfolder-invalid", "error", "repository.subfolder", f"invalid subfolder path: {sub}")


def check_website(c: Checker, url: Any) -> None:
    if not _is_str(url) or not url:
        return
    try:
        parts = urlsplit(url)
    except ValueError:
        c.add("website-url-invalid", "error", "websiteUrl", f"websiteUrl cannot be parsed: {url}")
        return
    if not parts.scheme:
        c.add("website-url-invalid", "error", "websiteUrl", f"websiteUrl must be absolute (include scheme): {url}")
    elif parts.scheme != "https":
        c.add("website-url-invalid", "error", "websiteUrl", f"websiteUrl must use https: {url}")
    bad = next((i for i, ch in enumerate(url) if ch in "\"'<> \t\n\r"), None)
    if bad is not None:
        c.add("website-url-invalid", "error", "websiteUrl", f"websiteUrl contains an invalid character {url[bad]!r} at position {bad}")


def check_icons(c: Checker, icons: Any) -> None:
    if icons is None:
        return
    if not isinstance(icons, list):
        c.add("wrong-type", "error", "icons", "icons must be an array")
        return
    for i, ic in enumerate(icons):
        p = f"icons[{i}]"
        if ic is None:
            continue
        if not isinstance(ic, dict):
            c.add("wrong-type", "error", p, "icon must be an object")
            continue
        unknown_keys(c, ic, "icon", p)
        src = ic.get("src")
        if not _is_str(src) or not src:
            c.add("required-missing", "error", f"{p}.src", "icon src is required")
        else:
            if len(src) > 255:
                c.add("icon-invalid", "error", f"{p}.src", "icon src is longer than 255 characters")
            parts = urlsplit(src)
            if not parts.scheme:
                c.add("icon-invalid", "error", f"{p}.src", f"icon src must be an absolute URL: {src}")
            elif parts.scheme != "https":
                c.add("icon-invalid", "error", f"{p}.src", f"icon src must use https (got {parts.scheme}): {src}")
        if ic.get("mimeType") is not None and ic["mimeType"] not in ("image/png", "image/jpeg", "image/jpg", "image/svg+xml", "image/webp"):
            c.add("icon-invalid", "error", f"{p}.mimeType", f"unsupported icon mimeType: {ic['mimeType']!r}")
        if ic.get("theme") is not None and ic["theme"] not in ("light", "dark"):
            c.add("icon-invalid", "error", f"{p}.theme", f"icon theme must be 'light' or 'dark', got {ic['theme']!r}")
        sizes = ic.get("sizes")
        if sizes is not None:
            if not isinstance(sizes, list) or not all(_is_str(s) and SIZE_RE.match(s) for s in sizes):
                c.add("icon-invalid", "error", f"{p}.sizes", "icon sizes must be strings like '48x48' or 'any'")


def check_variables(c: Checker, variables: Any, path: str) -> None:
    if variables is None:
        return
    if not isinstance(variables, dict):
        c.add("wrong-type", "error", path, "variables must be an object")
        return
    for k, v in variables.items():
        if v is not None:
            check_input(c, v, f"{path}.{k}", "kv")


def check_input(c: Checker, item: Any, path: str, kind: str) -> None:
    if item is None:
        return
    if not isinstance(item, dict):
        c.add("wrong-type", "error", path, "must be an object")
        return
    unknown_keys(c, item, kind, path)
    for k in ("description", "default", "value", "placeholder", "name", "valueHint"):
        check_type(c, item, k, str, path, "a string")
    for k in ("isRequired", "isSecret", "isRepeated"):
        check_type(c, item, k, bool, path, "a boolean")
    if item.get("format") not in (None, "") and item["format"] not in ("string", "number", "boolean", "filepath"):
        c.add("input-format", "error", f"{path}.format", f"format must be string, number, boolean or filepath, got {item['format']!r}")
    ch = item.get("choices")
    if ch is not None and (not isinstance(ch, list) or not all(_is_str(x) for x in ch)):
        c.add("wrong-type", "error", f"{path}.choices", "choices must be an array of strings")
    check_variables(c, item.get("variables"), f"{path}.variables")
    for k in ("value", "default"):
        v = item.get(k)
        if _is_str(v) and any(r.search(v) for r in SECRET_VALUE_RES):
            c.add("secret-literal", "error", f"{path}.{k}", f"{k} looks like a real credential; server.json is published publicly", "extra")


def check_argument(c: Checker, arg: Any, path: str) -> None:
    if arg is None:
        return
    if not isinstance(arg, dict):
        c.add("wrong-type", "error", path, "argument must be an object")
        return
    check_input(c, arg, path, "argument")
    t = arg.get("type")
    if t == "named":
        name = arg.get("name")
        if not name:
            c.add("named-argument-name-required", "error", f"{path}.name", "named argument needs a name")
            return
        if _is_str(name) and any(ch in name for ch in "<> $"):
            c.add("named-argument-name-invalid", "error", f"{path}.name", f"argument name must not embed a value or description: {name!r}")
        if _is_str(name):
            for k in ("value", "default"):
                v = arg.get(k)
                if _is_str(v) and v and v.startswith(name):
                    c.add("argument-value-starts-with-name", "error", f"{path}.{k}", f"{k} must not start with the argument name {name!r}: {v!r}")
    elif t == "positional":
        if "value" not in arg and "valueHint" not in arg:
            c.add("positional-argument-value-required", "error", path, "positional argument needs a value or a valueHint")
    else:
        c.add("argument-type-invalid", "error", f"{path}.type", f"argument type must be 'positional' or 'named', got {t!r}")


def check_kv(c: Checker, items: Any, path: str, what: str, secretish: bool = True) -> None:
    if not isinstance(items, list):
        c.add("wrong-type", "error", path, f"{what} must be an array")
        return
    for i, it in enumerate(items):
        p = f"{path}[{i}]"
        check_input(c, it, p, "kv")
        if not isinstance(it, dict):
            continue
        if not it.get("name"):
            c.add("missing-name", "warning", f"{p}.name", "entry has no name; clients cannot use it", "extra")
        elif secretish and _is_str(it["name"]) and SECRET_NAME_RE.search(it["name"]) and it.get("isSecret") is not True and not it.get("value") == "":
            has_default = bool(it.get("default"))
            c.add("secret-not-marked", "warning", p, f"'{it['name']}' looks like a credential but isSecret is not true" + (" and it has a default" if has_default else ""), "extra")


def check_local_transport(c: Checker, t: Any, path: str, available: set[str]) -> None:
    if not isinstance(t, dict):
        c.add("wrong-type", "error", path, "transport must be an object")
        return
    unknown_keys(c, t, "transport", path)
    check_type(c, t, "url", str, path, "a string")
    typ = t.get("type")
    if typ is None or typ == "":
        c.add("required-missing", "error", f"{path}.type", "transport type is required")
        return
    url = t.get("url")
    if typ == "stdio":
        if url:
            c.add("stdio-transport-url", "error", f"{path}.url", f"url must be empty for stdio transport, got: {url}")
    elif typ in ("streamable-http", "sse"):
        if not url:
            c.add("transport-url-required", "error", f"{path}.url", f"url is required for {typ} transport")
        else:
            if _is_str(url) and not SCHEMA_URL_PATTERN.match(url):
                c.add("transport-url-invalid", "error", f"{path}.url", f"url does not match the schema pattern: {url}")
            elif _is_str(url) and not templated_ok(url, available):
                undefined = [v for v in TEMPLATE_RE.findall(url) if v not in available]
                msg = f"url references undefined template variables {undefined}" if undefined else f"invalid transport URL: {url}"
                c.add("transport-url-invalid", "error", f"{path}.url", msg)
        if t.get("headers") is not None:
            check_kv(c, t["headers"], f"{path}.headers", "headers")
    else:
        c.add("transport-type-invalid", "error", f"{path}.type", f"unsupported transport type: {typ!r}")


def check_remote(c: Checker, r: Any, path: str) -> None:
    if r is None:
        r = {}
    if not isinstance(r, dict):
        c.add("wrong-type", "error", path, "remote must be an object")
        return
    unknown_keys(c, r, "transport", path)
    check_type(c, r, "url", str, path, "a string")
    check_variables(c, r.get("variables"), f"{path}.variables")
    typ, url = r.get("type"), r.get("url")
    if typ not in ("streamable-http", "sse"):
        c.add("remote-type-invalid", "error", f"{path}.type", f"remotes support streamable-http and sse, got {typ!r}")
        return
    if not url or not _is_str(url):
        c.add("remote-url-required", "error", f"{path}.url", f"url is required for {typ}")
        return
    variables = r.get("variables") if isinstance(r.get("variables"), dict) else {}
    if not SCHEMA_URL_PATTERN.match(url):
        c.add("remote-url-invalid", "error", f"{path}.url", f"url does not match the schema pattern: {url}")
        return
    undefined = [v for v in TEMPLATE_RE.findall(url) if v not in variables]
    if undefined:
        c.add("remote-url-invalid", "error", f"{path}.url", f"url references undefined template variables {undefined}")
    elif not remote_url_ok(url):
        if url.startswith("http://"):
            why = "remote URLs must use https"
        elif not basic_url_ok(url):
            why = "not a valid URL"
        else:
            why = "host is local, private or otherwise not public"
        c.add("remote-url-invalid", "error", f"{path}.url", f"{why}: {url}")
    if r.get("headers") is not None:
        check_kv(c, r["headers"], f"{path}.headers", "headers")


def oci_host(identifier: str) -> str:
    first = identifier.split("/", 1)[0]
    if "/" in identifier and ("." in first or ":" in first or first == "localhost"):
        return first.split(":")[0].lower()
    return "docker.io"


def check_package(c: Checker, pkg: Any, path: str) -> None:
    if pkg is None:  # a null list item becomes an empty package, which fails the required fields
        pkg = {}
    if not isinstance(pkg, dict):
        c.add("wrong-type", "error", path, "package must be an object")
        return
    unknown_keys(c, pkg, "package", path)
    for k in ("registryType", "identifier", "version", "registryBaseUrl", "runtimeHint", "fileSha256"):
        check_type(c, pkg, k, str, path, "a string")
    for k in ("registryType", "identifier"):
        require(c, pkg, k, path)
    if pkg.get("transport") is None:
        c.add("required-missing", "error", f"{path}.transport", "transport is required")
    rtype, ident = pkg.get("registryType"), pkg.get("identifier")
    if _is_str(ident) and " " in ident:
        c.add("package-identifier-spaces", "error", f"{path}.identifier", "package identifier cannot contain spaces")
    if _is_str(pkg.get("version")) and pkg["version"]:
        check_version(c, pkg["version"], f"{path}.version", True)
    sha = pkg.get("fileSha256")
    if _is_str(sha) and not SHA256_RE.match(sha):
        c.add("sha256-invalid", "error", f"{path}.fileSha256", "fileSha256 must be 64 lowercase hex characters")
    base = pkg.get("registryBaseUrl")
    if _is_str(base) and base and not basic_url_ok(base):
        c.add("registry-base-url-invalid", "error", f"{path}.registryBaseUrl", f"not a valid URI: {base}")
    # publish-time rules
    if _is_str(rtype) and rtype:
        if rtype not in REGISTRY_TYPES:
            c.add("registry-type-unsupported", "error", f"{path}.registryType", f"unsupported registry type {rtype!r}; supported: {', '.join(sorted(REGISTRY_TYPES))}", "publish")
        elif rtype in BASE_URLS and _is_str(base) and base and base.rstrip("/") != BASE_URLS[rtype].rstrip("/"):
            c.add("registry-base-url-mismatch", "error", f"{path}.registryBaseUrl", f"{rtype} packages must use {BASE_URLS[rtype]} (got {base})", "publish")
        if rtype == "oci" and _is_str(ident) and ident:
            host = oci_host(ident)
            if host not in OCI_HOSTS and not host.endswith(OCI_SUFFIXES):
                c.add("oci-registry-unsupported", "error", f"{path}.identifier", f"OCI registry '{host}' is not on the registry's allow list", "publish")
        if rtype == "mcpb":
            if not sha:
                c.add("mcpb-sha256-missing", "error", f"{path}.fileSha256", "mcpb packages need fileSha256", "publish")
            if _is_str(ident):
                host = (urlsplit(ident).hostname or "").lower()
                if host not in MCPB_HOSTS:
                    c.add("mcpb-host-unsupported", "error", f"{path}.identifier", "mcpb artifacts must be hosted on github.com or gitlab.com releases", "publish")
                if "mcp" not in ident.lower():
                    c.add("mcpb-identifier-no-mcp", "error", f"{path}.identifier", "mcpb identifier URL must contain the string 'mcp'", "publish")
        hint = pkg.get("runtimeHint")
        if rtype in RUNTIME_HINTS and _is_str(hint) and hint and hint != RUNTIME_HINTS[rtype]:
            c.add("runtime-hint-mismatch", "warning", f"{path}.runtimeHint", f"{rtype} packages normally use runtimeHint '{RUNTIME_HINTS[rtype]}', got '{hint}'", "extra")
    available: set[str] = set()
    for key in ("runtimeArguments", "packageArguments"):
        if pkg.get(key) is not None:
            if not isinstance(pkg[key], list):
                c.add("wrong-type", "error", f"{path}.{key}", f"{key} must be an array")
                continue
            for i, a in enumerate(pkg[key]):
                check_argument(c, a, f"{path}.{key}[{i}]")
                if isinstance(a, dict):
                    available.update(x for x in (a.get("name"), a.get("valueHint")) if _is_str(x) and x)
    if pkg.get("environmentVariables") is not None:
        check_kv(c, pkg["environmentVariables"], f"{path}.environmentVariables", "environmentVariables")
        if isinstance(pkg["environmentVariables"], list):
            available.update(e["name"] for e in pkg["environmentVariables"] if isinstance(e, dict) and _is_str(e.get("name")))
    if pkg.get("transport") is not None:
        check_local_transport(c, pkg["transport"], f"{path}.transport", available)


def check_sizes(c: Checker, obj: dict) -> None:
    raw = json.dumps(obj, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    if len(raw) > MAX_SERVER_BYTES:
        c.add("submission-too-large", "error", "$", f"server.json is {len(raw)} bytes; the registry limit is {MAX_SERVER_BYTES}", "publish")
        return
    if len(raw) <= MAX_STRING_BYTES:
        return

    def walk(v: Any, p: str) -> None:
        if isinstance(v, str):
            if len(v.encode("utf-8")) > MAX_STRING_BYTES:
                c.add("string-too-large", "error", p, f"string is {len(v.encode('utf-8'))} bytes; the limit is {MAX_STRING_BYTES}", "publish")
        elif isinstance(v, dict):
            for k, x in v.items():
                walk(x, f"{p}.{k}")
        elif isinstance(v, list):
            for i, x in enumerate(v):
                walk(x, f"{p}[{i}]")

    for key in ("packages", "remotes"):
        if key in obj:
            walk(obj[key], key)
    meta = obj.get("_meta")
    if isinstance(meta, dict):
        ext = meta.get("io.modelcontextprotocol.registry/publisher-provided")
        if ext is not None and len(json.dumps(ext, separators=(",", ":"), ensure_ascii=False).encode("utf-8")) > MAX_STRING_BYTES:
            c.add("meta-too-large", "error", "_meta", f"the publisher-provided _meta block exceeds {MAX_STRING_BYTES} bytes", "publish")


def check(obj: Any) -> list[Issue]:
    c = Checker()
    if not isinstance(obj, dict):
        c.add("not-an-object", "error", "$", f"server.json must be a JSON object, got {_type_name(obj)}")
        return c.issues
    unknown_keys(c, obj, "server", "")
    schema = obj.get("$schema")
    if not schema:
        c.add("schema-missing", "error", "$schema", "$schema is required (use https://static.modelcontextprotocol.io/schemas/%s/server.schema.json)" % CURRENT_SCHEMA)
    elif not _is_str(schema):
        c.add("wrong-type", "error", "$schema", "$schema must be a string")
    else:
        m = SCHEMA_VERSION_RE.search(schema)
        if not m:
            c.add("schema-unparseable", "error", "$schema", f"cannot find a schema version in {schema}")
        elif m.group(1) not in SCHEMA_VERSIONS:
            c.add("schema-version-unknown", "error", "$schema", f"schema version {m.group(1)} is not a released version ({', '.join(SCHEMA_VERSIONS)}); the registry rejects it")
        elif m.group(1) != CURRENT_SCHEMA:
            c.add("schema-deprecated", "warning", "$schema", f"schema {m.group(1)} is not the current version {CURRENT_SCHEMA}; the registry validates against the schema you name, and so does this linter")
            check_legacy(c, obj, m.group(1))
    for k in ("name", "description", "version"):
        require(c, obj, k, "")
    for k in ("name", "description", "version", "title", "websiteUrl"):
        check_type(c, obj, k, str, "", "a string")
    name = obj.get("name")
    if _is_str(name) and name:
        check_name(c, name)
    desc = obj.get("description")
    if _is_str(desc) and len(desc) > 100:
        c.add("description-length", "error", "description", f"description must be at most 100 characters (is {len(desc)})")
    title = obj.get("title")
    if _is_str(title):
        if len(title) > 100:
            c.add("title-length", "error", "title", f"title must be at most 100 characters (is {len(title)})")
        if "title" in obj and title and not title.strip():
            c.add("title-blank", "error", "title", "title cannot be only whitespace")
    ver = obj.get("version")
    if _is_str(ver) and ver:
        check_version(c, ver, "version", False)
    if "repository" in obj and obj["repository"] is not None:
        check_repository(c, obj["repository"], name if _is_str(name) else "")
    check_website(c, obj.get("websiteUrl"))
    check_icons(c, obj.get("icons"))
    for key, fn in (("packages", check_package), ("remotes", check_remote)):
        if obj.get(key) is not None:
            if not isinstance(obj[key], list):
                c.add("wrong-type", "error", key, f"{key} must be an array")
                continue
            for i, item in enumerate(obj[key]):
                fn(c, item, f"{key}[{i}]")
    if not obj.get("packages") and not obj.get("remotes"):
        c.add("no-install-path", "warning", "$", "neither packages nor remotes is set; clients will not know how to run this server", "extra")
    pk = [json.dumps([p.get("registryType"), p.get("identifier"), p.get("version")], sort_keys=True, default=str) for p in obj.get("packages", []) if isinstance(p, dict)] if isinstance(obj.get("packages"), list) else []
    if len(pk) != len(set(pk)):
        c.add("duplicate-package", "warning", "packages", "the same package (type, identifier, version) is listed more than once", "extra")
    meta = obj.get("_meta")
    if meta is not None and not isinstance(meta, dict):
        c.add("wrong-type", "error", "_meta", "_meta must be an object")
    elif isinstance(meta, dict):
        ext = meta.get("io.modelcontextprotocol.registry/publisher-provided")
        if ext is not None and not isinstance(ext, dict):
            c.add("wrong-type", "error", "_meta", "the publisher-provided _meta entry must be an object")
    check_sizes(c, obj)
    return c.issues


def check_legacy(c: Checker, obj: dict, version: str) -> None:
    """Rules that differ for a file that names an older released schema version.

    The registry reads every file into its current data model, then validates it
    against the schema version the file names:
      2025-07-09  packages use snake_case (`registry_type`) in that schema, but the
                  registry reads camelCase (`registryType`), so no package can pass
      <= 2025-09-29  every package needs a `version` (optional from 2025-10-11)
    Fields added in later versions are accepted by the old schemas, but clients that
    follow the old schema may ignore them; that is reported in the `extra` group.
    """
    packages = obj.get("packages") if isinstance(obj.get("packages"), list) else []
    if version == "2025-07-09" and packages:
        c.add("schema-legacy-packages", "error", "packages",
              "schema 2025-07-09 names package fields in snake_case (registry_type) while the registry reads camelCase "
              "(registryType), so a file with packages cannot pass; move to schema " + CURRENT_SCHEMA)
    elif version <= "2025-09-29":
        for i, pkg in enumerate(packages):
            if isinstance(pkg, dict) and not (_is_str(pkg.get("version")) and pkg.get("version")):
                c.add("package-version-required", "error", f"packages[{i}].version",
                      f"schema {version} requires a version on every package (optional from 2025-10-11)")
    newer = []
    for (kind, key), since in INTRODUCED.items():
        if version >= since:
            continue
        if kind == "server" and obj.get(key) is not None:
            newer.append((key, key, since))
        elif kind == "remote" and isinstance(obj.get("remotes"), list):
            for i, r in enumerate(obj["remotes"]):
                if isinstance(r, dict) and r.get(key) is not None:
                    newer.append((f"remotes[{i}].{key}", key, since))
        elif kind == "input":
            for path, item in _inputs(obj):
                if item.get(key) is not None:
                    newer.append((f"{path}.{key}", key, since))
    for path, key, since in newer:
        c.add("field-newer-than-schema", "info", path,
              f"{key} was added in schema {since}; the file names {version}, so tools that follow that schema may ignore it", "extra")


def _inputs(obj: dict):
    """(path, dict) for every argument, environment variable and header in packages and remotes."""
    for key in ("packages", "remotes"):
        items = obj.get(key)
        if not isinstance(items, list):
            continue
        for i, it in enumerate(items):
            if not isinstance(it, dict):
                continue
            groups = [("runtimeArguments", it), ("packageArguments", it), ("environmentVariables", it), ("headers", it)]
            if isinstance(it.get("transport"), dict):
                groups.append(("headers", it["transport"]))
            for field, holder in groups:
                vals = holder.get(field)
                if isinstance(vals, list):
                    base = f"{key}[{i}]" + (".transport" if holder is not it else "")
                    for j, v in enumerate(vals):
                        if isinstance(v, dict):
                            yield f"{base}.{field}[{j}]", v
