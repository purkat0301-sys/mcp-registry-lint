"""Run the official `mcp-publisher validate` over server.json documents.

Used only by the agreement measurement. The binary is third-party and lives
outside this repository (default: corpus/bin/mcp-publisher next to the repo).
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor

ISSUE_RE = re.compile(r"^\d+\. \[(error|warning)\] (.*?) \((schema|semantic)\)\s*$")
REF_RE = re.compile(r"^\s+Reference: (\S+)")


def parse(output: str) -> list[dict]:
    issues: list[dict] = []
    cur = None
    for line in output.splitlines():
        m = ISSUE_RE.match(line)
        if m:
            cur = {"level": m.group(1), "path": m.group(2), "kind": m.group(3), "ref": "", "msg": ""}
            issues.append(cur)
            continue
        if cur is None:
            continue
        r = REF_RE.match(line)
        if r:
            cur["ref"] = r.group(1)
        elif line.strip() and not cur["msg"]:
            cur["msg"] = line.strip()
    return issues


def parse_http_error(output: str) -> list[dict]:
    """`validate` can also fail with the registry API's 422 body (a JSON document)."""
    m = re.search(r"Error: invalid JSON: (.*)", output)
    if m:  # the Go decoder rejected a value of the wrong type
        return [{"level": "error", "path": "$", "kind": "decode", "ref": "go-decode", "msg": m.group(1)[:200]}]
    start = output.find('{"title"')
    if start < 0:
        return []
    try:
        body, _ = json.JSONDecoder().raw_decode(output[start:])
    except ValueError:
        return []
    return [{"level": "error", "path": str(e.get("location", "")), "kind": "http", "ref": "http-%s" % body.get("status", ""), "msg": str(e.get("message", ""))} for e in body.get("errors", [])]


def run_one(binary: str, doc: object, timeout: int = 60) -> dict:
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "server.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(doc, f)
        p = subprocess.run([binary, "validate", path], capture_output=True, text=True, timeout=timeout, cwd=td)
    out = p.stdout + p.stderr
    issues = parse(out) or parse_http_error(out)
    return {"exit": p.returncode, "issues": issues, "raw_tail": out[-400:] if p.returncode and not issues else ""}


def run_many(binary: str, docs: list, workers: int = 8) -> list[dict]:
    with ThreadPoolExecutor(workers) as ex:
        return list(ex.map(lambda d: run_one(binary, d), docs))
