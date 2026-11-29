"""Local check of the ownership markers the registry looks for at publish time.

The registry verifies, after you publish a package, that the package itself
names the server it belongs to:

  npm    package.json "mcpName" equals the server name
  pypi   the README contains the line  mcp-name: <server name>
  nuget  same README token
  cargo  same README token, but visible (HTML comments are stripped)
  oci    the image has the label io.modelcontextprotocol.server.name

This module reads the project folder and checks those markers before you
publish, so a failed publish does not cost a package version.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .rules import Issue

COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
README_NAMES = ("README.md", "README.rst", "README.txt", "README", "readme.md")
LABEL_KEY = "io.modelcontextprotocol.server.name"


def _is_name_char(ch: str) -> bool:
    return ch.isascii() and (ch.isalnum() or ch in "._-/")


def _boundary(rest: str) -> bool:
    return rest == "" or not _is_name_char(rest[0]) or rest.startswith("-->") or rest.startswith("--!>")


def find_token(text: str, name: str) -> tuple[bool, str]:
    """Return (found as a complete token, trailing character if only a prefix match)."""
    token = "mcp-name: " + name
    start, glued = 0, ""
    while True:
        i = text.find(token, start)
        if i < 0:
            return False, glued
        rest = text[i + len(token):]
        if _boundary(rest):
            return True, ""
        glued = rest[0]
        start = i + 1


def _read(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def _readme(root: Path) -> tuple[Path | None, str | None]:
    pyproject = root / "pyproject.toml"
    text = _read(pyproject)
    if text:
        m = re.search(r'(?m)^\s*readme\s*=\s*"([^"]+)"', text) or re.search(r'(?m)^\s*readme\s*=\s*\{[^}]*file\s*=\s*"([^"]+)"', text)
        if m:
            p = root / m.group(1)
            body = _read(p)
            if body is not None:
                return p, body
    for n in README_NAMES:
        body = _read(root / n)
        if body is not None:
            return root / n, body
    return None, None


def _dockerfile_labels(text: str) -> dict[str, str]:
    labels: dict[str, str] = {}
    joined = re.sub(r"\\\s*\n", " ", text)
    for line in joined.splitlines():
        s = line.strip()
        if not s.upper().startswith("LABEL "):
            continue
        for m in re.finditer(r'("?)([\w.\-/]+)\1=("([^"]*)"|\'([^\']*)\'|(\S+))', s[6:]):
            labels[m.group(2)] = m.group(4) or m.group(5) or m.group(6) or ""
    return labels


def check_project(obj: Any, root: Path) -> list[Issue]:
    issues: list[Issue] = []
    if not isinstance(obj, dict) or not isinstance(obj.get("packages"), list):
        return issues
    name = obj.get("name")
    if not isinstance(name, str) or not name:
        return issues
    repo = obj.get("repository") if isinstance(obj.get("repository"), dict) else {}
    sub = repo.get("subfolder") if isinstance(repo.get("subfolder"), str) else ""
    base = root / sub if sub and (root / sub).is_dir() else root

    def add(code: str, level: str, path: str, msg: str) -> None:
        issues.append(Issue(code, level, path, msg, "publish"))

    for i, pkg in enumerate(obj["packages"]):
        if not isinstance(pkg, dict):
            continue
        t, p = pkg.get("registryType"), f"packages[{i}]"
        if t == "npm":
            raw = _read(base / "package.json")
            if raw is None:
                add("own-npm-package-json-missing", "warning", p, f"no package.json found in {base}; cannot check mcpName")
                continue
            try:
                pj = json.loads(raw)
            except ValueError as exc:
                add("own-npm-package-json-invalid", "error", p, f"package.json is not valid JSON: {exc}")
                continue
            mcp_name = pj.get("mcpName") if isinstance(pj, dict) else None
            if mcp_name is None:
                add("own-npm-mcpname-missing", "error", p, f'package.json has no "mcpName"; add "mcpName": "{name}"')
            elif mcp_name != name:
                add("own-npm-mcpname-mismatch", "error", p, f'package.json mcpName is "{mcp_name}" but server.json name is "{name}"')
            if isinstance(pj, dict):
                if pkg.get("identifier") and pj.get("name") and pj["name"] != pkg["identifier"]:
                    add("own-npm-name-mismatch", "warning", p, f'package.json name "{pj["name"]}" differs from identifier "{pkg["identifier"]}"')
                if pkg.get("version") and pj.get("version") and pj["version"] != pkg["version"]:
                    add("own-npm-version-mismatch", "warning", p, f'package.json version "{pj["version"]}" differs from the listed version "{pkg["version"]}"')
        elif t in ("pypi", "nuget", "cargo"):
            where, body = _readme(base)
            if body is None:
                add("own-readme-missing", "warning", p, f"no README found in {base}; the registry looks for 'mcp-name: {name}' in the package description")
                continue
            visible = COMMENT_RE.sub("", body) if t == "cargo" else body
            ok, glued = find_token(visible, name)
            if ok:
                continue
            if t == "cargo" and find_token(body, name)[0]:
                add("own-token-hidden", "error", p, f"{where.name} has the mcp-name token only inside an HTML comment; crates.io strips comments, so the registry cannot see it")
            elif glued:
                add("own-token-glued", "error", p, f"{where.name} contains 'mcp-name: {name}' but it is followed by {glued!r}; put the token on its own line")
            else:
                add("own-token-missing", "error", p, f"{where.name} does not contain the line 'mcp-name: {name}'")
        elif t == "oci":
            df = None
            for cand in ("Dockerfile", "dockerfile", "Containerfile"):
                body = _read(base / cand)
                if body is not None:
                    df = body
                    break
            if df is None:
                add("own-oci-dockerfile-missing", "info", p, f"no Dockerfile found in {base}; the image must carry the label {LABEL_KEY}={name}")
                continue
            labels = _dockerfile_labels(df)
            if LABEL_KEY not in labels:
                add("own-oci-label-missing", "error", p, f'Dockerfile has no LABEL {LABEL_KEY}="{name}"')
            elif labels[LABEL_KEY] != name:
                add("own-oci-label-mismatch", "error", p, f'Dockerfile label {LABEL_KEY} is "{labels[LABEL_KEY]}" but the server name is "{name}"')
    return issues
