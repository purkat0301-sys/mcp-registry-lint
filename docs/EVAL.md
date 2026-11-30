# What was measured

Run on 2026-11-29 with `eval/run_eval.py`. The oracle is the official `mcp-publisher validate` v1.8.21 (modelcontextprotocol/registry, run as a downloaded binary).
Every label below, valid or invalid, comes from it; nothing was labelled by hand. The registry entries are a snapshot of the public registry API
(6,000 latest versions) used for measurement only. They are not in this repository, nothing was copied from them, and only counts are published.
The oracle is not fully offline: its schema stage calls the registry service, and a few documents got no verdict from a network error and were retried or excluded (0 in the final live run).

## 1. Live registry entries

oracle gave no verdict (network error) for 0 document(s); excluded

== current schema
documents: 5449
both say invalid: 2   both say valid: 5447
we say invalid, oracle valid (extra): 0   we say valid, oracle invalid (missed): 0
verdict agreement: 100.00%   our precision vs oracle: 100.0%   recall vs oracle: 100.0%

== older schema
documents: 551
both say invalid: 49   both say valid: 495
we say invalid, oracle valid (extra): 0   we say valid, oracle invalid (missed): 7
verdict agreement: 98.73%   our precision vs oracle: 100.0%   recall vs oracle: 87.5%

The 7 entries missed on older schemas are files that name an older schema version (for example one that requires `registry_type` in snake_case, or a `version` on every package). The registry checks those against the old schema; this tool applies the current rules. Only 2 of the 5,449 current-schema entries are invalid for the oracle, so that 100% says little about recall on the current schema. Sections 2 and 3 exist for that.

## 2. Mechanical mutations

25 oracle-valid entries (13 with packages, 12 without, seed 7) were broken in 41 mechanical ways, plus 12 harmless changes as controls. The oracle labelled every result.
`n` is the number of mutated documents (a mutation that does not apply to a document is skipped, so package mutations have fewer than 25).

```
base documents: 25 (oracle-valid entries, half with packages, seed 7)
mutation                          n  oracle  ours  agree
version-caret-range              25      25    25     25
version-wildcard                 25      25    25     25
version-latest-server            25      25    25     25
package-version-latest           13      13    13     13
package-version-tilde            13      13    13     13
name-no-slash                    25      25    25     25
name-two-slashes                 25      25    25     25
name-underscore-namespace        25      25    25     25
name-trailing-dot                25      25    25     25
description-empty                25      25    25     25
description-101-chars            25      25    25     25
drop-description                 25      25    25     25
drop-name                        25      25    25     25
drop-version                     25      25    25     25
drop-schema                      25      25    25     25
repo-url-not-github              25      25    25     25
repo-source-unknown              25      25    25     25
repo-subfolder-absolute          25      25    25     25
repo-subfolder-dotdot            25      25    25     25
website-http                     25      25    25     25
website-relative                 25      25    25     25
icon-http                        25      25    25     25
icon-bad-mime                    25      25    25     25
remote-http                      25      25    25     25
remote-localhost                 25      25    25     25
remote-private-ip                25      25    25     25
remote-bad-type                  25      25    25     25
remote-undefined-template        25      25    25     25
package-drop-identifier          13      13    13     13
package-bad-transport-type       13      13    13     13
package-stdio-with-url           13      13    13     13
package-http-without-url         13      13    13     13
package-bad-sha256               13      13    13     13
arg-positional-empty             13      13    13     13
arg-named-space-in-name          13      13    13     13
arg-named-no-name                13      13    13     13
arg-value-starts-with-name       13      13    13     13
arg-bad-type                     13      13    13     13
title-blank                      25      25    25     25
name-wrong-type                  25      25    25     25
env-var-not-object               13      13    13     13
identity                         25       0     0     25
description-valid-text           25       0     0     25
add-title                        25       0     0     25
add-https-icon                   25       0     0     25
add-https-website                25       0     0     25
add-secret-env                   13       0     0     13
add-https-remote                 25       0     0     25
version-prerelease               25       0     0     25
named-arg-ok                     13       0     0     13
positional-with-hint             13       0     0     13
subfolder-ok                     25       0     0     25
typo-unknown-key                 25       0     0     25

documents: 1133
both say invalid: 869   both say valid: 264
we say invalid, oracle valid (extra): 0   we say valid, oracle invalid (missed): 0
verdict agreement: 100.00%   our precision vs oracle: 100.0%   recall vs oracle: 100.0%

```

This shows the rules match the oracle on documents shaped like real entries. It does not show how many real-world mistakes exist.

## 3. Random fuzzing

Each batch changes 1 or 2 random places in oracle-valid current-schema entries (replace a value with `null`, `""`, a number, a list, a URL, ..., delete a key, or insert a key). Half the batches draw from entries that have packages. Documents the oracle rejects while decoding (wrong JSON types) count as invalid.

| Seed | Documents | Both invalid | Both valid | We said invalid, oracle valid | We said valid, oracle invalid | Notes |
|---|---:|---:|---:|---:|---:|---|
| 11 | 2,000 | 1,168 | 832 | 0 | 0 | used to find bugs |
| 23 | 2,000 | 1,229 | 771 | 0 | 0 | used to find bugs |
| 31 | 2,000 | 1,161 | 839 | 0 | 0 | found one more bug on a later rerun of seed 11 |
| 41 | 2,000 | 1,264 | 736 | 0 | 0 | run once after the last fix |

Before the fixes the first batch (seed 11) had 36 documents where we were stricter than the oracle and later 8 where we were more lenient. What fuzzing found and fixed:

- a crash when a package field was a list (it was used as a dictionary key);
- `null` treated as a wrong type, although the registry treats it as not set; and the reverse, `null` list entries in `packages` and `remotes`, which the registry rejects;
- empty `version`, `format` and header names accepted by the registry but rejected by us;
- missing type checks for `variables`, `choices`, `_meta` and transport URLs;
- an empty icon `mimeType`, which the registry rejects.

## Not measured

The `publish` and `extra` rule groups (registry allow-lists, size limits, the ownership check, heuristics) have no oracle here and are covered by unit tests only.

## 4. Older schema versions (v0.2.0)

Run on 2026-11-30 with `python eval/run_eval.py legacy --bases 20 --seed 13`, same oracle (`mcp-publisher validate` v1.8.21). 20 oracle-valid current-schema entries from the snapshot (10 with packages, 10 remote-only) were re-labelled with every older released schema version, `draft` and `2025-01-01`, in up to five variants each. Every label comes from the oracle. Run once, after the version rules were written.

```
documents: 511
both say invalid: 249   both say valid: 262
we say invalid, oracle valid (extra): 0   we say valid, oracle invalid (missed): 0
verdict agreement: 100.00%   our precision vs oracle: 100.0%   recall vs oracle: 100.0%
```

| Variant | What changes |
|---|---|
| `as-is` | only `$schema` |
| `drop-package-version` | every package loses `version` |
| `snake-case-packages` | package fields renamed to the 2025-07-09 snake_case names |
| `add-title-icons` | `title` and an `icons` entry added |
| `remote-url-variables` | first remote gets a `{tenant}` URL and `variables` |

What the oracle showed: unknown versions (`draft`, `2025-01-01`) are always rejected; 2025-07-09 files with packages are always rejected, with camelCase fields (schema: `registry_type` required) and with snake_case ones (the registry then sees an empty `registryType`); up to 2025-09-29 a package without `version` is rejected; newer fields (`title`, `icons`, remote `variables`) are accepted by older versions. The variants are mechanical, so this shows the rules agree with the oracle, not how often these cases occur.

Re-scored with v0.2.0, section 1's 551 older-schema entries agree 551 of 551 (56 invalid, 495 valid). The 7 v0.1.0 misses were studied while writing the rules, so that is a development result.
