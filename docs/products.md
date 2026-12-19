# Per-product guide

[中文](products.zh-CN.md) · [Manual](manual.md) · [Overview](../README.md)

This is a standalone CLI; it does not install into any product. It
reads each product's existing config files and only creates missing
targets. PyPI not published yet; run from source:
`PYTHONPATH=src python3 -m tongwen <command>`.

## Overview

| Product | Reads | Writes | Trigger | Boundary |
|---|---|---|---|---|
| Generic | `AGENTS.md`, `.agents/skills/*/SKILL.md`, `skills/*/SKILL.md`, `.mcp.json` | never the source | manual doctor/plan | read-only |
| Claude Code | `CLAUDE.md`, `.claude/skills/`, `.claude/settings.json` | creates `CLAUDE.md` if missing | manual sync --apply | create only |
| Codex | `.codex/config.toml` parsed + audited | never | manual doctor | read-only; permission semantics differ |
| Cursor | `.cursor/rules/*.mdc` | creates `.cursor/rules/agents.mdc` if missing (alwaysApply frontmatter) | manual sync --apply | create only |
| DSH | `.dsh/` inventory only | never | manual doctor | format unverified |
| CI | all of the above in-repo | never | pipeline runs `doctor --json` | read-only; exit 1 on errors as a gate |

## Per product

### Generic (AGENTS.md / SKILL.md / MCP)

The source of truth. `AGENTS.md` is the default sync source
(`--source` to change); skills are inventoried by frontmatter
`name` with duplicate-shadowing warnings; `.mcp.json` is checked
for bad format and plaintext secrets. A secret-bearing source
locks sync entirely.

### Claude Code

Reads `CLAUDE.md` (drift-checked against AGENTS.md),
`.claude/skills/`, `.claude/settings.json` (bad JSON, secrets,
bypassPermissions). Writes only a missing `CLAUDE.md` created from
the source; existing-and-different is a conflict, never overwritten.
This tool is not a Claude Code plugin; there is no plugin install.

### Codex

Reads `.codex/config.toml`: parsing, bad TOML, secrets,
approval_policy=never / danger-full-access warnings. Never writes —
approval and sandbox semantics differ from other products, so
findings go to a human.

### Cursor

Reads `.cursor/rules/*.mdc` (rules join directive-conflict checks).
Writes only a missing `agents.mdc` with `alwaysApply: true`
frontmatter plus the source text; existing rules untouched.

### DSH

Format not verified locally: `.dsh/` is inventoried and marked
unverified, never parsed or written. Support follows verification,
not guesswork.

### CI

Read-only wiring: run `doctor --json` in the pipeline; error
findings exit 1 as a gate, warnings do not block. Do not run
`sync --apply` in CI — file creation is a human-confirmed local act.

## Choosing

- Just want to know whether products agree: `doctor`.
- Want to fill in the missing copy: `plan`, review the diff,
  then `sync --apply`.
- Team drift prevention: read-only doctor gate in CI plus manual
  local apply.
