"""Command line: mcp-registry-lint server.json [--project DIR]"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .project import check_project
from .rules import LEVELS, Issue, check

COLORS = {"error": "31", "warning": "33", "info": "36"}
GROUPS = ("validate", "publish", "extra")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="mcp-registry-lint", description="Offline checks for MCP registry server.json files.")
    p.add_argument("paths", nargs="*", type=Path, default=[Path("server.json")], help="server.json files, or folders searched recursively (default: ./server.json)")
    p.add_argument("--project", type=Path, metavar="DIR", help="package project folder; also checks the ownership markers there (mcpName, README token, Dockerfile label)")
    p.add_argument("--groups", default=",".join(GROUPS), help="comma-separated rule groups to run: validate, publish, extra (default: all)")
    p.add_argument("--strict", action="store_true", help="exit 1 on warnings too")
    p.add_argument("--level", choices=list(LEVELS), default="warning", help="lowest level to show (default: warning)")
    p.add_argument("--ignore", default="", help="comma-separated rule codes to skip")
    p.add_argument("--format", choices=["text", "json", "github"], default="text")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return p


def _files(paths: list[Path]) -> tuple[list[Path], list[str]]:
    out, errors = [], []
    for path in paths:
        if path.is_file():
            out.append(path)
        elif path.is_dir():
            out.extend(sorted(p for p in path.rglob("server.json") if p.is_file()))
        else:
            errors.append(f"not found: {path}")
    return out, errors


def lint_text(text: str, project: Path | None = None) -> list[Issue]:
    try:
        obj = json.loads(text)
    except ValueError as exc:
        pos = f" at line {exc.lineno} column {exc.colno}" if hasattr(exc, "lineno") else ""
        msg = getattr(exc, "msg", str(exc))
        return [Issue("invalid-json", "error", "$", f"not valid JSON{pos}: {msg}")]
    issues = check(obj)
    if project is not None:
        issues += check_project(obj, project)
    return issues


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    groups = {g.strip() for g in args.groups.split(",") if g.strip()}
    bad = groups - set(GROUPS)
    if bad:
        print(f"unknown group(s): {', '.join(sorted(bad))}", file=sys.stderr)
        return 2
    files, errors = _files(args.paths)
    ignore = {c.strip() for c in args.ignore.split(",") if c.strip()}
    shown_level = LEVELS[args.level]
    results: list[tuple[str, list[Issue]]] = []
    for f in files:
        try:
            text = f.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeDecodeError) as exc:
            errors.append(f"cannot read {f}: {exc}")
            continue
        issues = [i for i in lint_text(text, args.project) if i.group in groups and i.code not in ignore]
        results.append((str(f), issues))
    if not files and not errors:
        errors.append("no server.json found")
    for e in errors:
        print(e, file=sys.stderr)
    if errors and not results:
        return 2

    counts = {"error": 0, "warning": 0, "info": 0}
    for _, issues in results:
        for i in issues:
            counts[i.level] += 1
    if args.format == "json":
        print(json.dumps([{"file": f, "issues": [i.__dict__ for i in iss if LEVELS[i.level] <= shown_level]} for f, iss in results], indent=2))
    else:
        tty = sys.stdout.isatty()
        for f, issues in results:
            shown = [i for i in issues if LEVELS[i.level] <= shown_level]
            for i in shown:
                if args.format == "github":
                    print(f"::{'notice' if i.level == 'info' else i.level} file={f},title={i.code}::{i.path}: {i.message}")
                else:
                    tag = f"\033[{COLORS[i.level]}m{i.level:<7}\033[0m" if tty else f"{i.level:<7}"
                    print(f"{f}: {tag} {i.code:<32} {i.path}: {i.message}")
            if not shown and args.format == "text":
                print(f"{f}: ok")
        if args.format == "text":
            print(f"{len(results)} file(s): {counts['error']} error(s), {counts['warning']} warning(s), {counts['info']} info")
    if errors:
        return 2
    return 1 if counts["error"] or (args.strict and counts["warning"]) else 0
