"""Agreement of mcp-registry-lint with the official `mcp-publisher validate`.

The official validator is the third-party oracle: every label below comes from
it, none from us. Only aggregate counts are printed; the registry entries
themselves are never written into this repository.

  python eval/run_eval.py live      --servers FILE --binary PATH [--cache FILE]
  python eval/run_eval.py mutations --servers FILE --binary PATH [--bases N]
  python eval/run_eval.py fuzz      --servers FILE --binary PATH [--n N]
  python eval/run_eval.py legacy    --servers FILE --binary PATH [--bases N]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "src"))

import oracle  # noqa: E402
from mcp_registry_lint.rules import check  # noqa: E402
from mcp_registry_lint.rules import CURRENT_SCHEMA as CURRENT  # noqa: E402
from mutators import BENIGN, INVALIDATING  # noqa: E402


def ours_invalid(doc) -> bool:
    return any(i.level == "error" and i.group == "validate" for i in check(doc))


def inconclusive(res: dict) -> bool:
    """The oracle failed without naming an issue (for example a DNS timeout)."""
    return res["exit"] != 0 and not any(i["level"] == "error" for i in res["issues"])


def oracle_invalid(res: dict) -> bool:
    return any(i["level"] == "error" for i in res["issues"])


def cached(binary: str, docs: list, cache: Path | None, workers: int) -> list[dict]:
    store: dict = {}
    if cache and cache.exists():
        store = json.loads(cache.read_text())
    keys = [hashlib.sha256(json.dumps(d, sort_keys=True).encode()).hexdigest() for d in docs]
    todo = [(k, d) for k, d in zip(keys, docs) if k not in store or inconclusive(store[k])]
    if todo:
        for (k, _), r in zip(todo, oracle.run_many(binary, [d for _, d in todo], workers)):
            store[k] = r
        if cache:
            cache.write_text(json.dumps(store))
    return [store[k] for k in keys]


def table(tp: int, fp: int, fn: int, tn: int) -> str:
    n = tp + fp + fn + tn
    agree = (tp + tn) / n * 100 if n else 0
    prec = tp / (tp + fp) * 100 if tp + fp else float("nan")
    rec = tp / (tp + fn) * 100 if tp + fn else float("nan")
    return (f"documents: {n}\n"
            f"both say invalid: {tp}   both say valid: {tn}\n"
            f"we say invalid, oracle valid (extra): {fp}   we say valid, oracle invalid (missed): {fn}\n"
            f"verdict agreement: {agree:.2f}%   our precision vs oracle: {prec:.1f}%   recall vs oracle: {rec:.1f}%")


def _tally(rows) -> tuple[int, int, int, int]:
    tp = fp = fn = tn = 0
    for o, m in rows:
        tp += o and m
        fp += (not o) and m
        fn += o and (not m)
        tn += (not o) and (not m)
    return tp, fp, fn, tn


def cmd_live(a) -> int:
    docs = json.loads(Path(a.servers).read_text())
    res = cached(a.binary, docs, Path(a.cache) if a.cache else None, a.workers)
    groups: dict[str, list] = {"current schema": [], "older schema": []}
    skipped = 0
    extra, missed = Counter(), Counter()
    for d, r in zip(docs, res):
        if inconclusive(r):
            skipped += 1
            continue
        o, m = oracle_invalid(r), ours_invalid(d)
        cur = CURRENT in str(d.get("$schema", ""))
        groups["current schema" if cur else "older schema"].append((o, m))
        if cur and m and not o:
            for i in check(d):
                if i.level == "error" and i.group == "validate":
                    extra[i.code] += 1
        if cur and o and not m:
            for i in r["issues"]:
                if i["level"] == "error":
                    missed[i["ref"].split("#")[-1] or i["path"].split("[")[0]] += 1
    print(f"oracle gave no verdict (network error) for {skipped} document(s); excluded")
    for name, rows in groups.items():
        print(f"\n== {name}")
        print(table(*_tally(rows)))
    if extra:
        print("\nour error codes on current-schema documents the oracle accepts:", dict(extra.most_common(8)))
    if missed:
        print("oracle error references we did not flag on current-schema documents:", dict(missed.most_common(8)))
    return 0


def cmd_mutations(a) -> int:
    docs = json.loads(Path(a.servers).read_text())
    rnd = random.Random(a.seed)
    base_res = cached(a.binary, docs[: a.pool], Path(a.cache) if a.cache else None, a.workers)
    clean = [d for d, r in zip(docs[: a.pool], base_res) if not inconclusive(r) and not oracle_invalid(r) and (d.get("packages") or d.get("remotes"))]
    with_pkg = [d for d in clean if d.get("packages")]
    other = [d for d in clean if not d.get("packages")]
    bases = rnd.sample(with_pkg, min(a.bases // 2 + a.bases % 2, len(with_pkg))) + rnd.sample(other, min(a.bases // 2, len(other)))
    jobs, meta = [], []
    for name, fn in INVALIDATING + BENIGN:
        for b in bases:
            m = fn(b)
            if m is not None:
                jobs.append(m)
                meta.append(name)
    res = cached(a.binary, jobs, Path(a.cache) if a.cache else None, a.workers)
    per = defaultdict(lambda: [0, 0, 0, 0])  # n, oracle invalid, ours invalid, agree
    tot = [0, 0, 0, 0]
    benign_names = {n for n, _ in BENIGN}
    for name, doc, r in zip(meta, jobs, res):
        if inconclusive(r):
            continue
        o, m = oracle_invalid(r), ours_invalid(doc)
        for row in (per[name], tot):
            row[0] += 1
            row[1] += o
            row[2] += m
            row[3] += (o == m)
    print(f"base documents: {len(bases)} (oracle-valid entries, half with packages, seed {a.seed})")
    print(f"{'mutation':<30}{'n':>5}{'oracle':>8}{'ours':>6}{'agree':>7}")
    for name, _ in INVALIDATING + BENIGN:
        if name in per:
            n, o, m, ag = per[name]
            mark = "" if ag == n else "  <-- differs"
            print(f"{name:<30}{n:>5}{o:>8}{m:>6}{ag:>7}{mark}")
    tp = fp = fn = tn = 0
    for name, doc, r in zip(meta, jobs, res):
        if inconclusive(r):
            continue
        o, m = oracle_invalid(r), ours_invalid(doc)
        tp += o and m
        fp += (not o) and m
        fn += o and (not m)
        tn += (not o) and (not m)
    print()
    print(table(tp, fp, fn, tn))
    return 0


POOL = [None, True, False, 0, 5, 1.5, "", " ", "x", "ab", "https://example.com", "http://example.com", "latest", "^1.0.0", "1.0.0", [], {}, ["a"], {"a": 1}, "a" * 300, "-x", "io.github.a/b", "stdio", "streamable-http", "named", "positional", "npm", "oci"]


def _paths(node, prefix=()):
    yield prefix
    if isinstance(node, dict):
        for k, v in node.items():
            yield from _paths(v, prefix + (k,))
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from _paths(v, prefix + (i,))


def _get(node, path):
    for p in path:
        node = node[p]
    return node


def fuzz_doc(rnd: random.Random, doc: dict) -> dict:
    import copy

    d = copy.deepcopy(doc)
    for _ in range(rnd.choice([1, 1, 2])):
        paths = [p for p in _paths(d) if p]
        path = rnd.choice(paths)
        parent = _get(d, path[:-1])
        op = rnd.choice(["replace", "replace", "delete", "insert"])
        if op == "delete":
            if isinstance(parent, dict):
                del parent[path[-1]]
            else:
                parent.pop(path[-1])
        elif op == "replace":
            parent[path[-1]] = copy.deepcopy(rnd.choice(POOL))
        else:
            target = _get(d, path)
            if isinstance(target, dict):
                target[rnd.choice(["type", "url", "name", "value", "version", "source", "transport", "x"])] = copy.deepcopy(rnd.choice(POOL))
    return d


def cmd_fuzz(a) -> int:
    docs = json.loads(Path(a.servers).read_text())
    cache = Path(a.cache) if a.cache else None
    base_res = cached(a.binary, docs, cache, a.workers)
    good = [d for d, r in zip(docs, base_res) if not inconclusive(r) and not oracle_invalid(r) and CURRENT in str(d.get('$schema', ''))]
    with_pkg = [d for d in good if d.get("packages")]
    rest = [d for d in good if not d.get("packages")]
    rnd = random.Random(a.seed)
    jobs = []
    for i in range(a.n):
        pool = with_pkg if i % 2 == 0 and with_pkg else rest or with_pkg
        jobs.append(fuzz_doc(rnd, rnd.choice(pool)))
    res = cached(a.binary, jobs, cache, a.workers)
    tp = fp = fn = tn = 0
    extra, missed = Counter(), Counter()
    skipped = 0
    for d, r in zip(jobs, res):
        if inconclusive(r):
            skipped += 1
            continue
        o, m = oracle_invalid(r), ours_invalid(d)
        tp += o and m
        tn += (not o) and (not m)
        if m and not o:
            fp += 1
            for i in check(d):
                if i.level == "error" and i.group == "validate":
                    extra[i.code] += 1
        if o and not m:
            fn += 1
            for i in r["issues"]:
                if i["level"] == "error":
                    missed[i["ref"].split("#")[-1] or i["path"]] += 1
    if skipped:
        print(f"oracle gave no verdict (network error) for {skipped} document(s); excluded")
    print(f"fuzzed documents: {a.n} (random leaf replace/delete/insert on oracle-valid entries, seed {a.seed})")
    print(table(tp, fp, fn, tn))
    if extra:
        print("our error codes on documents the oracle accepts:", dict(extra.most_common(10)))
    if missed:
        print("oracle error references we did not flag:", dict(missed.most_common(10)))
    if a.dump:
        bad = [(d, r) for d, r in zip(jobs, res) if not inconclusive(r) and oracle_invalid(r) != ours_invalid(d)]
        Path(a.dump).write_text(json.dumps([{"doc": d, "oracle": r["issues"], "ours": [i.__dict__ for i in check(d)]} for d, r in bad]))
    return 0


SNAKE = {"registryType": "registry_type", "registryBaseUrl": "registry_base_url", "fileSha256": "file_sha256",
         "runtimeHint": "runtime_hint", "runtimeArguments": "runtime_arguments", "packageArguments": "package_arguments",
         "environmentVariables": "environment_variables"}


def _schema(doc, version):
    d = json.loads(json.dumps(doc))
    d["$schema"] = f"https://static.modelcontextprotocol.io/schemas/{version}/server.schema.json"
    return d


def legacy_variants(doc, version):
    """(name, document) pairs: a current-valid entry re-labelled with an older or unknown schema version."""
    out = [("as-is", _schema(doc, version))]
    if doc.get("packages"):
        d = _schema(doc, version)
        for p in d["packages"]:
            p.pop("version", None)
        out.append(("drop-package-version", d))
        d = _schema(doc, version)
        d["packages"] = [{SNAKE.get(k, k): v for k, v in p.items()} for p in d["packages"]]
        out.append(("snake-case-packages", d))
    d = _schema(doc, version)
    d["title"] = "Example title"
    d["icons"] = [{"src": "https://example.com/icon.png", "mimeType": "image/png"}]
    out.append(("add-title-icons", d))
    if doc.get("remotes"):
        d = _schema(doc, version)
        d["remotes"][0]["url"] = "https://{tenant}.example.com/mcp"
        d["remotes"][0]["variables"] = {"tenant": {"description": "Tenant id", "isRequired": True}}
        out.append(("remote-url-variables", d))
    return out


def cmd_legacy(a) -> int:
    from mcp_registry_lint.rules import SCHEMA_VERSIONS
    docs = json.loads(Path(a.servers).read_text())
    rnd = random.Random(a.seed)
    current = [d for d in docs if CURRENT in str(d.get("$schema", ""))]
    pool = rnd.sample([d for d in current if d.get("packages")], a.bases // 2) + \
        rnd.sample([d for d in current if d.get("remotes") and not d.get("packages")], a.bases - a.bases // 2)
    base_res = cached(a.binary, pool, Path(a.cache) if a.cache else None, a.workers)
    bases = [d for d, r in zip(pool, base_res) if not inconclusive(r) and not oracle_invalid(r)]
    versions = [v for v in SCHEMA_VERSIONS if v != CURRENT] + ["draft", "2025-01-01"]
    jobs, meta = [], []
    for v in versions:
        for b in bases:
            for name, d in legacy_variants(b, v):
                jobs.append(d)
                meta.append((v, name))
    res = cached(a.binary, jobs, Path(a.cache) if a.cache else None, a.workers)
    per = defaultdict(lambda: [0, 0, 0, 0])
    rows, skipped = [], 0
    for (v, name), doc, r in zip(meta, jobs, res):
        if inconclusive(r):
            skipped += 1
            continue
        o, m = oracle_invalid(r), ours_invalid(doc)
        row = per[(v, name)]
        row[0] += 1
        row[1] += o
        row[2] += m
        row[3] += (o == m)
        rows.append((o, m))
    print(f"base documents: {len(bases)} oracle-valid current-schema entries (seed {a.seed}); no verdict: {skipped}")
    print(f"{'schema':<12}{'variant':<24}{'n':>5}{'oracle':>8}{'ours':>6}{'agree':>7}")
    for (v, name), (n, o, m, ag) in per.items():
        print(f"{v:<12}{name:<24}{n:>5}{o:>8}{m:>6}{ag:>7}" + ("" if ag == n else "  <-- differs"))
    print()
    print(table(*_tally(rows)))
    return 0


def main() -> int:
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("live", "mutations", "fuzz", "legacy"):
        s = sub.add_parser(name)
        s.add_argument("--servers", required=True)
        s.add_argument("--binary", required=True)
        s.add_argument("--cache")
        s.add_argument("--workers", type=int, default=12)
        if name == "mutations":
            s.add_argument("--bases", type=int, default=25)
            s.add_argument("--pool", type=int, default=6000)
            s.add_argument("--seed", type=int, default=7)
        if name == "legacy":
            s.add_argument("--bases", type=int, default=20)
            s.add_argument("--seed", type=int, default=13)
        if name == "fuzz":
            s.add_argument("--n", type=int, default=1500)
            s.add_argument("--seed", type=int, default=11)
            s.add_argument("--dump", help="write disagreeing documents to FILE (stays outside the repo)")
    a = p.parse_args()
    return {"live": cmd_live, "mutations": cmd_mutations, "fuzz": cmd_fuzz, "legacy": cmd_legacy}[a.cmd](a)


if __name__ == "__main__":
    raise SystemExit(main())
