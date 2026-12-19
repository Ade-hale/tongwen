# Manual

[中文](manual.zh-CN.md) · [Overview](../README.md) · [Per-product guide](products.md)

## Contents

Triggering · Commands · Exit codes · Doctor checks · Reading reports ·
Configuration tiers · Apply and backup · FAQ · Residuals

## Triggering

| Mode | Trigger | Writes |
|---|---|---|
| `doctor` | manual command | never |
| `plan` | manual command | never (dry-run diff preview) |
| `sync` | manual command | nothing by default; `--apply` creates missing files only |
| CI | `doctor --json` in a pipeline you wire up | never (read-only) |
| Automatic | no daemon, no file watching, nothing scanned until invoked | — |

The tool never pushes, comments, or takes any outward action.

## Commands

```bash
tongwen doctor [root] [--json]     # read-only audit, root defaults to .
tongwen plan [root] [--source AGENTS.md]
tongwen sync [root] [--source AGENTS.md] [--apply]
tongwen config validate <file>     # validate a config file
```

PyPI not published yet; run from source:
`PYTHONPATH=src python3 -m tongwen ...`.

- `--source`: source instruction file, default `AGENTS.md`. A missing
  source or a source containing a likely secret locks the whole plan.
- `--json` (doctor): machine-readable items + findings.
- `--apply` (sync): executes creates only; conflicts and no-ops stay.

## Exit codes

| Case | Code |
|---|---|
| doctor, no error findings (warn/info allowed) | 0 |
| doctor, error findings (secret, bad JSON/TOML, broken link) | 1 |
| plan/sync locked (missing or secret-bearing source) | 1 |
| plan/sync normal (conflicts awaiting a human included) | 0 |
| config validate errors (locked key, bad type, missing file) | 1 |
| config validate clean or warnings only | 0 |
| argument errors (argparse) | 2 |

## Doctor checks

- **Inventory**: per-product config and skills; duplicate skill names
  warn about shadowing (load order decides who wins).
- **Drift**: AGENTS.md vs CLAUDE.md content mismatch.
- **Rule conflicts**: same directive, opposite polarity
  (never/always, Chinese 禁止/必须 included).
- **Broken references**: relative Markdown links to missing paths;
  broken symlinks.
- **Bad formats**: JSON/TOML parse errors, reported cleanly.
- **Plaintext secrets**: private-key headers, api_key/token/secret/
  password assignments, bearer and sk- shapes; file and line only,
  values never echoed; placeholders and `${ENV}` references skipped.
- **Permission widening**: bypassPermissions, danger-full-access,
  approval_policy=never, allow_all=true,
  --dangerously-skip-permissions warn only.

## Reading reports

- `error`: fix before syncing (move secrets to env vars, repair
  formats, restore broken links).
- `warn`: human judgment — drift may be intentional, shadowing depends
  on load order, widening may be deliberate.
- `info`: inventory notes (empty project, unverified DSH format).
- Plan actions: `CREATE`, `CONFLICT` (merge by hand), `NOOP`,
  `LOCKED` (refused, with reason).

## Configuration tiers

Optional TOML config, checked by `config validate`:

- **Free to change**: `source`, `targets`, `strict`, `backup_dir`;
  bad types error with the key named.
- **Warn on change**: unknown keys warn and are ignored.
- **Locked**: `sync_secrets`, `copy_secrets`, `widen_permissions`,
  `overwrite_conflicts`, `force`, `skip_backup`, `auto_apply`
  (hyphen/case variants included) are rejected on sight — secrets
  never sync, permissions never propagate, conflicts never
  overwritten, apply always backs up, never auto-apply.

## Apply and backup

`sync --apply` executes creates only (atomic temp-file + rename);
a target created after planning is skipped as a conflict, never
overwritten. The manifest lands in
`.tongwen-backup/<timestamp>/applied.json`; rollback is
deleting the listed files.

## FAQ

- **Drift warning but my files differ on purpose?** Expected.
  Content-level detection cannot tell intent; confirm and move on.
  Plan still never overwrites the conflict.
- **Why never write Codex config?** Permission/approval semantics
  differ from other products; audit only.
- **Secret in the source file?** Doctor errors; plan/sync lock
  entirely until removed. The value never appears in reports.
- **Can it sync automatically?** No, by design: no daemon,
  `--apply` is always typed by a human. In CI, run read-only doctor.
- **DSH?** Format unverified locally; inventoried, never written.

## Residuals

- Content-level drift: intentional per-product rules also warn.
- Rule conflicts catch explicit polarity only, not semantics.
- MCP entry-level merge and env rewriting not done.
- Windows symlink/junction degradation unverified.
- PyPI not published yet; install from source for now.
