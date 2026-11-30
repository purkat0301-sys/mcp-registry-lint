# Changelog

Dates are Asia/Shanghai.

## [0.2.0] - 2026-11-30
- Schema-version-aware rules: a file is checked against the released version it names (2025-07-09 to 2025-12-11). New `validate` rules: `schema-version-unknown` (for example `draft`; the registry rejects it), `schema-legacy-packages` (a 2025-07-09 file with packages cannot pass), `package-version-required` (up to 2025-09-29). New `extra` info `field-newer-than-schema` for `title`, `icons`, `placeholder` and remote `variables` in files that name an older version.
- `eval/run_eval.py legacy`: oracle-labelled older-schema variants. 511 of 511 agree with `mcp-publisher validate` 1.8.21; the older-schema part of the live snapshot now agrees 551 of 551 (development figure). See docs/EVAL.md section 4.
- 16 new tests whose expected verdicts are the oracle's labels for variants of `examples/good/server.json`.

## [0.1.0] - 2026-11-29
- Schema and semantic checks for `server.json` (`validate` group), publish-time rules (`publish`), and extra heuristics (`extra`).
- `--project DIR` ownership check: npm `mcpName`, README `mcp-name:` token (PyPI, NuGet, Cargo), Dockerfile label (OCI).
- Text, JSON and GitHub annotation output; `--strict`, `--level`, `--ignore`, `--groups`.
- Agreement measurement against `mcp-publisher validate` in docs/EVAL.md.
