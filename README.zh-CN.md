# Tongwen · 同文

![Tongwen](assets/banner.svg)

> 书同文：一份配置，处处通用。

[English](README.md) · [使用手册](docs/manual.zh-CN.md) · [分产品对照](docs/products.zh-CN.md)

<p>
  <a href="https://github.com/Ade-hale/tongwen/actions/workflows/test.yml"><img src="https://github.com/Ade-hale/tongwen/actions/workflows/test.yml/badge.svg" alt="CI"></a>
  <img src="https://img.shields.io/badge/python-%E2%89%A53.10-blue" alt="Python ≥ 3.10">
  <img src="https://img.shields.io/badge/license-MIT-green" alt="License: MIT">
  <img src="https://img.shields.io/badge/dependencies-zero-brightgreen" alt="Zero dependencies">
</p>

你给 Claude Code 写了 `CLAUDE.md`，给 Codex 维护着 `AGENTS.md`，
Cursor 里还有一份 `.cursor/rules/`。某天你改了一条规矩——只改了
其中一份。于是三个 agent 开始按三套规矩干活，你还以为它们读的是
同一本谱。

这个工具先**只读体检**：各家现在读的是什么、哪里漂移、哪里互相
打架、哪里躺着明文密钥；再给一份 **dry-run 同步计划**让你看清
会创建什么、什么冲突；确认后 `--apply` 也只创建缺失文件，
冲突永不自动覆盖。

## 为什么又一个同步器

同步赛道已经很挤（rulesync、Vercel skills CLI、chezmoi 等）。
它不拼覆盖家数，差异化只有三条：

1. **不发明新格式**：以 `AGENTS.md` + `SKILL.md` + 标准 MCP 配置
   本身为源，不要求私有源目录、不学新 DSL。
2. **只读体检优先**：`doctor` 先回答问题，不写任何文件。
3. **安全合并**：默认 dry-run diff 预览；密钥与权限放宽永不传播；
   已存在且不同的目标是冲突，报告待人合并。

## 三个命令

| 命令 | 做什么 | 写盘 |
|---|---|---|
| `doctor` | 清点各产品配置；查漂移、规则冲突、失效引用、坏格式、明文密钥（只报位置）、权限放宽 | 永不 |
| `plan` | 同步计划预览：将创建什么、什么冲突、什么已一致，附 diff | 永不 |
| `sync --apply` | 只创建缺失目标（原子写 + 备份清单），冲突保持原样 | 只创建 |

```bash
PYTHONPATH=src python3 -m tongwen doctor .          # 只读体检
PYTHONPATH=src python3 -m tongwen plan .            # 计划预览
PYTHONPATH=src python3 -m tongwen sync . --apply    # 只创建缺失
PYTHONPATH=src python3 -m tongwen config validate cfg.toml
```

## 流程

```mermaid
flowchart LR
    A[发现各产品配置] --> B[doctor 只读体检]
    B --> C{漂移 / 冲突 / 密钥?}
    C -->|先修| B
    C -->|干净| D[plan dry-run 预览]
    D --> E[sync --apply 只创建缺失]
    E --> F[备份清单 applied.json]
```

## 覆盖范围

| 产品 | 发现/解析 | 同步写入 |
|---|---|---|
| 通用 AGENTS.md / SKILL.md / .mcp.json | ✅ | 源，不写 |
| Claude Code（CLAUDE.md、.claude/skills、settings） | ✅ | CLAUDE.md 缺失时创建 |
| Codex（.codex/config.toml） | ✅ 体检 | 不写（权限语义不同） |
| Cursor（.cursor/rules/*.mdc） | ✅ | agents.mdc 缺失时创建 |
| DSH | 仅清点，格式未验证 | 不写 |

分产品细节见 [分产品对照](docs/products.zh-CN.md)。

## 真实运行（2026-12-19）

对 Pawlish 仓库只读体检：清点 4 项（AGENTS.md、CLAUDE.md、
.mcp.json、skills/pawlish/SKILL.md），报 1 条漂移警告——两份指令
本就有意不同，属内容级判定的已知形态，需人判断；退出码 0。
`plan` 给出 CLAUDE.md 冲突（不覆盖）+ Cursor 规则待创建。

## 锁定边界（不可配置关闭）

- 明文密钥只报文件与行号、永不回显、永不随同步复制；
  源文件含疑似密钥时同步整体拒绝。
- 权限放宽设置（bypassPermissions、approval_policy=never 等）
  只警告，永不传播到其他产品。
- 冲突永不自动覆盖；`--apply` 必留备份清单。
- 未知/未验证格式只清点不写入；无守护进程、不监听文件变化。

配置三层（自由改 / 改了提醒 / 锁定）见
[使用手册](docs/manual.zh-CN.md)。

## 诚实边界

- 漂移判定是内容级：有意为不同产品写不同规则也会警告。
- 规则冲突只识别显式指令极性（never/always、禁止/必须），
  语义矛盾查不出。
- DSH 格式未验证，仅清点；MCP 条目级合并未做。
- PyPI 尚未发布，现阶段从源码安装。Python ≥3.10，零依赖，MIT。
