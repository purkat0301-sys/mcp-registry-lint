> **Publishing an MCP server to the official registry? Start here.**
> mcp-registry-lint checks your `server.json` offline against the registry's schema and semantic rules, and checks the ownership markers in your package (`mcpName`, the README `mcp-name:` line, the Docker label) before you publish. Zero dependencies, exit code for CI.

<div align="center">

# mcp-registry-lint

**Pre-publish checks for MCP registry `server.json` files.**

[![CI](https://github.com/purkat0301-sys/mcp-registry-lint/actions/workflows/ci.yml/badge.svg)](https://github.com/purkat0301-sys/mcp-registry-lint/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776AB.svg)](pyproject.toml)
[![Dependencies: 0](https://img.shields.io/badge/dependencies-0-brightgreen.svg)](pyproject.toml)

<img src="docs/broken.svg" alt="mcp-registry-lint listing errors and warnings for a broken example server.json" width="900">

<sub>Real output on the made-up file in <a href="examples">examples/</a>, made with <a href="https://github.com/purkat0301-sys/readme-shots">readme-shots</a>. See also <a href="https://github.com/purkat0301-sys/mcp-preflight">mcp-preflight</a> to check the MCP servers configured on your machine.</sub>

</div>

---

## Why

Publishing to the MCP registry has two stages. The first checks your `server.json`: a version like `^1.2.0`, a `latest` package version, a repository URL that points at a branch, a remote on `http://` or `localhost`. The second checks, after your package is already published, that the package names your server (`mcpName` in `package.json`, an `mcp-name:` line in the PyPI README, a label on the image). A mistake in the second stage costs you a package version.
This tool runs both checks on your machine, in CI, with no network and no Go binary.

## Quick start

```bash
pip install git+https://github.com/purkat0301-sys/mcp-registry-lint

mcp-registry-lint                              # ./server.json
mcp-registry-lint server.json --project .      # also check package.json / README / Dockerfile
mcp-registry-lint path/to/repo --strict        # every server.json under a folder; warnings fail too
```

## What it checks

Rules come in three groups (`--groups validate,publish,extra`):

| Group | What | Examples |
|---|---|---|
| `validate` | What `mcp-publisher validate` reports: the JSON schema and the semantic rules | `name-format`, `version-range`, `version-reserved`, `repository-url-invalid`, `remote-url-invalid` (http, localhost, private IPs, undefined `{variables}`), `named-argument-name-invalid`, `positional-argument-value-required`, `icon-invalid`, `wrong-type`, `required-missing` |
| `publish` | Rules the registry applies when you publish | unsupported `registryType`, wrong `registryBaseUrl`, OCI registry not on the allow list, MCPB host and `fileSha256`, size limits, and with `--project`: `own-npm-mcpname-missing`, `own-token-missing`, `own-token-glued`, `own-token-hidden`, `own-oci-label-missing` |
| `extra` | Our own checks the registry does not make | `unknown-key` (typos such as `descripton`), `secret-not-marked`, `secret-literal`, `runtime-hint-mismatch`, `github-namespace-mismatch`, `duplicate-package`, `no-install-path` |

The ownership check reads your project folder: `package.json` for npm, the README (or the file named in `pyproject.toml`) for PyPI, NuGet and Cargo, and the `Dockerfile` for OCI images. For Cargo the token must be visible, because crates.io strips HTML comments; for PyPI and NuGet a hidden `<!-- mcp-name: ... -->` is fine.

<div align="center"><img src="docs/ownership.svg" alt="mcp-registry-lint reporting an mcp-name token that is glued to a longer server name" width="900"></div>

Options: `--strict`, `--level error|warning|info`, `--ignore code,code`, `--groups`, `--format text|json|github`. Exit codes: `0` clean, `1` errors (or warnings with `--strict`), `2` unreadable input.

## Use it in CI

```yaml
- run: pip install git+https://github.com/purkat0301-sys/mcp-registry-lint
- run: mcp-registry-lint server.json --project . --format github
```

## What was measured

[docs/EVAL.md](docs/EVAL.md) has the numbers. The official `mcp-publisher validate` (v1.8.21) is the oracle: every "should this be valid" label comes from it, none from us.

- On **6,000 live registry entries** (a snapshot of the public API, used for measurement only and not included here): agreement on 5,449 entries that use the current schema was 100% (2 invalid, 5,447 valid). On the 551 entries that name an older schema it was 98.7% for v0.1.0, which applied the current rules to every file. v0.2.0 applies the rules of the version a file names and agrees on all 551, but the 7 v0.1.0 misses were studied to write those rules, so that figure is a development result, not a claim.
- **Older schema versions**: 511 documents made from 20 valid current-schema entries, re-labelled with each older released version, `draft` and an unreleased date, with and without package versions, snake_case package fields, newer fields (`title`, `icons`) and remote URL variables. The oracle labelled every document; v0.2.0 agreed on 511 of 511 (249 invalid, 262 valid). It was run once, after the rules were written, but the variants are mechanical, so it shows the version rules match, not how common these mistakes are.
- 1,133 mechanical mutations of 25 valid entries (41 kinds of breakage plus 12 harmless changes as controls) and four batches of 2,000 randomly fuzzed entries were labelled by the oracle. The last batch was run once after the final fix and is the only one not used to find bugs; see the EVAL file for all of them.
- Fuzzing found real bugs in the first version (a crash on unhashable values, `null` handled as an error although the registry treats it as unset, missing type checks); they are fixed and covered by tests.
- 149 unit tests, on Python 3.10 to 3.13.

## Limits

- The `validate` group is compared with the oracle; the `publish` and `extra` groups are not. The oracle cannot check ownership or registry allow-lists without a published package, so those rules follow the registry documentation and are covered by unit tests only.
- The registry validates a file against the schema version it names. This tool knows the released versions 2025-07-09 to 2025-12-11 and the rules that differ between them (an unknown version such as `draft` is an error; 2025-07-09 files with packages cannot pass; up to 2025-09-29 every package needs a `version`; fields newer than the named version get an `info` note). Other differences in older versions that the measurement did not exercise may still be missed.
- It does not resolve DNS, fetch the package, check malware or vulnerability lists, or check that a remote URL answers. A remote host that does not resolve passes here and can still fail at publish time.
- The `extra` checks are heuristics. `secret-not-marked` goes by variable names, and `secret-literal` only knows common token shapes.

## Compared with other options

- **`mcp-publisher validate`** from [modelcontextprotocol/registry](https://github.com/modelcontextprotocol/registry) is the authority and is more complete: it uses the exact schema file for each version. It is a Go binary, and its schema stage talks to the registry service (we saw it return the registry's HTTP 422 errors). Use it as the final check. This tool is the offline version for CI and editors, plus the local ownership check.
- A GitHub search on 2026-11-29 for MCP registry validation found publishing helpers (for example actions that publish a `server.json` from CI) but no other offline validator. They were not run.

## Develop

```bash
python -m pip install -r requirements-dev.txt -e .
python -m pytest
```

`eval/` contains the agreement measurement; it needs the oracle binary and a snapshot of registry entries, neither of which is in this repository. Dependencies are pinned in `requirements-dev.txt`, and the workflow actions are pinned to commit SHAs. Plan: [ROADMAP.md](ROADMAP.md). Changes: [CHANGELOG.md](CHANGELOG.md).

## License

MIT, see [LICENSE](LICENSE). The rules are written from the registry's public documentation and from the oracle's observable behaviour; no registry code is included.
