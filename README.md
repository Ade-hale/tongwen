# Tongwen · 同文

![Tongwen](assets/banner.svg)

> One script for every agent.

[中文](README.zh-CN.md) · [Manual](docs/manual.md) · [Per-product guide](docs/products.md)

<p>
  <a href="https://github.com/Ade-hale/tongwen/actions/workflows/test.yml"><img src="https://github.com/Ade-hale/tongwen/actions/workflows/test.yml/badge.svg" alt="CI"></a>
  <img src="https://img.shields.io/badge/python-%E2%89%A53.12-blue" alt="Python ≥ 3.12">
  <img src="https://img.shields.io/badge/license-MIT-green" alt="License: MIT">
  <img src="https://img.shields.io/badge/dependencies-zero-brightgreen" alt="Zero dependencies">
</p>

You wrote `CLAUDE.md` for Claude Code, keep `AGENTS.md` for Codex,
and Cursor reads its own `.cursor/rules/`. One day you change a rule —
in one file. Now three agents follow three rulebooks, and you still
think they share one score.

This tool starts with a **read-only audit**: what each product
actually reads, where rules drift or contradict, where plaintext
secrets sit. Then a **dry-run sync plan** shows what would be created
and what conflicts. Even `--apply` only creates missing files;
conflicts are never auto-overwritten.

## Why another sync tool

The sync space is crowded (rulesync, Vercel's skills CLI, chezmoi).
This project does not compete on breadth. Three differences:

1. **No new format.** `AGENTS.md` + `SKILL.md` + standard MCP config
   are the source of truth; no private source directory, no new DSL.
2. **Doctor first.** `doctor` answers questions and writes nothing.
3. **Safe merge.** Dry-run diff by default; secrets and permission
   widening never propagate; differing targets are conflicts for a
   human to merge.

## Three commands

| Command | What it does | Writes |
|---|---|---|
| `doctor` | Inventory; drift, rule conflicts, broken references, bad formats, plaintext secrets (location only), permission widening | never |
| `plan` | Sync plan preview: creates, conflicts, no-ops, with diffs | never |
| `sync --apply` | Creates missing targets only (atomic write + backup manifest); conflicts untouched | creates only |

```bash
PYTHONPATH=src python3 -m tongwen doctor .
PYTHONPATH=src python3 -m tongwen plan .
PYTHONPATH=src python3 -m tongwen sync . --apply
PYTHONPATH=src python3 -m tongwen config validate cfg.toml
```

## Flow

```mermaid
flowchart LR
    A[Discover product configs] --> B[doctor read-only audit]
    B --> C{Drift / conflict / secret?}
    C -->|fix first| B
    C -->|clean| D[plan dry-run preview]
    D --> E[sync --apply creates missing]
    E --> F[backup manifest applied.json]
```

## Coverage

| Product | Discover/parse | Sync writes |
|---|---|---|
| Generic AGENTS.md / SKILL.md / .mcp.json | yes | source, never written |
| Claude Code (CLAUDE.md, .claude/skills, settings) | yes | creates CLAUDE.md if missing |
| Codex (.codex/config.toml) | audit only | never (permission semantics differ) |
| Cursor (.cursor/rules/*.mdc) | yes | creates agents.mdc if missing |
| DSH | inventory only, format unverified | never |

Details: [per-product guide](docs/products.md).

## Real run (2026-12-19)

Read-only audit of the Pawlish repository: 4 items inventoried
(AGENTS.md, CLAUDE.md, .mcp.json, skills/pawlish/SKILL.md), one drift
warning — the two instruction files differ on purpose, a known shape
of content-level detection that needs human judgment; exit code 0.
`plan` reported a CLAUDE.md conflict (not overwritten) plus a Cursor
rule to create.

## Locked boundaries (cannot be configured off)

- Plaintext secrets are reported by file and line only, never echoed,
  never copied; a source containing a likely secret refuses sync.
- Permission-widening settings warn only and never propagate.
- Conflicts are never auto-overwritten; `--apply` always leaves a
  backup manifest.
- Unknown or unverified formats are inventoried, never written.
  No daemon, no file watching.

Configuration tiers (free / warn-on-change / locked) are in the
[manual](docs/manual.md).

## Honest boundaries

- Drift detection is content-level: intentionally different per-product
  rules also warn.
- Rule conflicts only catch explicit directive polarity
  (never/always); semantic contradictions are out of reach.
- DSH format unverified, inventory only; MCP entry-level merge not done.
- PyPI not published yet; install from source for now.
  Python >= 3.12, zero dependencies, MIT.
