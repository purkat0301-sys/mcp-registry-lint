# Changelog

Dates are Asia/Shanghai.

## [0.1.0] - 2026-11-29
- Schema and semantic checks for `server.json` (`validate` group), publish-time rules (`publish`), and extra heuristics (`extra`).
- `--project DIR` ownership check: npm `mcpName`, README `mcp-name:` token (PyPI, NuGet, Cargo), Dockerfile label (OCI).
- Text, JSON and GitHub annotation output; `--strict`, `--level`, `--ignore`, `--groups`.
- Agreement measurement against `mcp-publisher validate` in docs/EVAL.md.
