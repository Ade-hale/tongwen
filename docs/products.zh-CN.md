# 分产品对照

[English](products.md) · [使用手册](manual.zh-CN.md) · [概览](../README.zh-CN.md)

本工具是独立 CLI，不装进任何产品；它读各产品已有的配置文件，
只在缺失时创建目标。PyPI 尚未发布，现阶段从源码运行：
`PYTHONPATH=src python3 -m tongwen <命令>`。

## 总表

| 产品 | 它读什么 | 它写什么 | 触发 | 权限边界 |
|---|---|---|---|---|
| 通用 | `AGENTS.md`、`.agents/skills/*/SKILL.md`、`skills/*/SKILL.md`、`.mcp.json` | 不写源 | 手动 doctor/plan | 只读 |
| Claude Code | `CLAUDE.md`、`.claude/skills/`、`.claude/settings.json` | `CLAUDE.md` 缺失时由源创建 | 手动 sync --apply | 只创建，不覆盖 |
| Codex | `.codex/config.toml` 解析+体检 | 永不写 | 手动 doctor | 只读，权限语义不同 |
| Cursor | `.cursor/rules/*.mdc` | `.cursor/rules/agents.mdc` 缺失时创建（alwaysApply frontmatter） | 手动 sync --apply | 只创建，不覆盖 |
| DSH | `.dsh/` 仅清点 | 永不写 | 手动 doctor | 格式未验证 |
| CI | 仓库内全部上述配置 | 永不写 | 流水线跑 `doctor --json` | 只读，error 退出码 1 可作门禁 |

## 逐产品说明

### 通用（AGENTS.md / SKILL.md / MCP）

源头所在。`AGENTS.md` 是默认同步源（`--source` 可改）；
skill 按 frontmatter `name` 清点，同名遮蔽警告；
`.mcp.json` 查坏格式与明文密钥。源含疑似密钥时同步整体锁定。

### Claude Code

读 `CLAUDE.md`（与 AGENTS.md 比漂移）、`.claude/skills/`、
`.claude/settings.json`（查坏 JSON、密钥、bypassPermissions）。
写：仅当 `CLAUDE.md` 缺失时由源创建；已存在且不同 = 冲突，
永不覆盖。注意：本工具不是 Claude Code 插件，没有插件安装命令。

### Codex

读 `.codex/config.toml`：解析、查坏 TOML、密钥、
approval_policy=never / danger-full-access 警告。
永不写入——审批与沙箱语义与他家不同，自动改写风险高；
发现问题报告给人改。

### Cursor

读 `.cursor/rules/*.mdc`（含 frontmatter 的规则文件参与
指令冲突检查）。写：仅当 `agents.mdc` 缺失时创建，
带 `alwaysApply: true` frontmatter + 源全文；已有规则不动。

### DSH

本机未验证其配置格式：`.dsh/` 只清点并标注 unverified，
不解析、不写入。验证后再谈支持，不编造格式。

### CI

只读接入：流水线里跑 `doctor --json`，error 级发现退出码 1
作门禁；warn 不拦。不要在 CI 里跑 `sync --apply`——
创建文件应由人确认后本地执行。

## 选择指南

- 只想知道各家读的是否一致：`doctor`。
- 想补齐缺失的那份：`plan` 看 diff，确认后 `sync --apply`。
- 团队防漂移：CI 只读 doctor 门禁 + 本地手动 apply。
