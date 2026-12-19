# 使用手册

[English](manual.md) · [概览](../README.zh-CN.md) · [分产品对照](products.zh-CN.md)

## 目录

触发方式 · 命令详解 · 退出码 · doctor 检查项 · 报告解读 ·
配置治理三层 · apply 与备份 · 常见问题 · 残余与未验证

## 触发方式

| 方式 | 触发 | 写盘 |
|---|---|---|
| `doctor` | 手动命令 | 永不 |
| `plan` | 手动命令 | 永不（dry-run diff 预览） |
| `sync` | 手动命令 | 默认不写；`--apply` 只创建缺失文件 |
| CI | 手动接入后随流水线跑 `doctor --json` | 永不（只读） |
| 自动触发 | 无守护进程、不监听文件变化、未接入不扫 | — |

对外动作（推送、发评论）本工具一概不做。

## 命令详解

```bash
tongwen doctor [root] [--json]     # 只读体检，默认 root=.
tongwen plan [root] [--source AGENTS.md]
tongwen sync [root] [--source AGENTS.md] [--apply]
tongwen config validate <file>     # 校验配置文件
```

PyPI 尚未发布，现阶段从源码跑：`PYTHONPATH=src python3 -m tongwen ...`。

- `--source`：同步源指令文件，默认 `AGENTS.md`。源不存在或源含
  疑似密钥时计划整体锁定（locked），不产生任何创建动作。
- `--json`（doctor）：机器可读报告，含 items 清单与 findings。
- `--apply`（sync）：只执行 create；冲突与 noop 保持原样。

## 退出码

| 场景 | 退出码 |
|---|---|
| doctor 无 error 级发现（可有 warn/info） | 0 |
| doctor 有 error（明文密钥、坏 JSON/TOML、断链、不可读） | 1 |
| plan/sync 计划被锁定（源缺失或源含密钥） | 1 |
| plan/sync 正常（含冲突待人合并） | 0 |
| config validate 有 error（锁定键、坏类型、文件缺失） | 1 |
| config validate 通过或仅警告 | 0 |
| 参数错误（argparse） | 2 |

## doctor 检查项

- **清单**：各产品配置与 skill；同名 skill 遮蔽警告
  （duplicate-skill，实际谁生效取决于产品加载顺序）。
- **漂移**：AGENTS.md 与 CLAUDE.md 内容不一致（instruction-drift）。
- **规则冲突**：同一指令极性相反（never X vs always X，
  禁止/必须，中英指令词）。
- **失效引用**：Markdown 相对链接指向不存在路径；断裂符号链接。
- **坏格式**：JSON/TOML 解析错误，干净报告不抛栈。
- **明文密钥**：私钥头、api_key/token/secret/password 赋值、
  bearer、sk- 形态；只报文件与行号，永不回显值；
  占位符与 `${ENV}` 引用不报。
- **权限放宽**：bypassPermissions、danger-full-access、
  approval_policy=never、allow_all=true、
  --dangerously-skip-permissions 只警告。

## 报告解读

- `error`：先修再谈同步（密钥移环境变量、修坏格式、补断链）。
- `warn`：需人判断——漂移可能有意、遮蔽看加载顺序、
  权限放宽确认是否本意。
- `info`：清点信息（空项目、DSH 未验证格式）。
- plan 动作：`CREATE` 将创建、`CONFLICT` 待人合并、
  `NOOP` 已一致、`LOCKED` 整体拒绝并说明原因。

## 配置治理三层

可选配置文件（TOML），`config validate` 校验：

- **自由改**：`source`、`targets`、`strict`、`backup_dir`；
  坏类型报错并指出键名。
- **改了提醒**：未知键警告并忽略（不生效）。
- **锁定不可改**：`sync_secrets`、`copy_secrets`、
  `widen_permissions`、`overwrite_conflicts`、`force`、
  `skip_backup`、`auto_apply` 等键出现即拒绝，含连字符与
  大小写变体——密钥永不同步、权限永不传播、冲突永不覆盖、
  apply 必留备份清单、永不自动 apply。

## apply 与备份

`sync --apply` 只执行 create（原子写：临时文件 + rename）；
若目标在计划后被别人创建，按冲突跳过不覆盖。创建清单写入
`.tongwen-backup/<时间戳>/applied.json`，
回滚即删除所列文件。冲突文件保持原样，报告逐条说明。

## 常见问题

- **漂移警告但我就是故意写不同的？** 正常。内容级判定分不清
  有意与疏忽，确认有意即可忽略；plan 仍不会覆盖冲突文件。
- **为什么不写 Codex 配置？** 权限/审批语义与他家不同，
  自动改写风险高，只体检不写。
- **密钥在源文件里会怎样？** doctor 报 error；plan/sync 整体
  锁定拒绝，直到移除。值永不出现在报告里。
- **能自动同步吗？** 不能，也不会加：无守护进程，
  `--apply` 永远要人敲。CI 里只建议跑只读 doctor。
- **DSH 呢？** 本机未验证其格式，仅清点标注 unverified，永不写。

## 残余与未验证

- 漂移判定内容级，有意分产品规则也会警告。
- 规则冲突只识别显式指令极性，语义矛盾查不出。
- MCP server 条目级合并、env 语法改写未做。
- Windows symlink/junction 降级未验证。
- PyPI 尚未发布，现阶段从源码安装。
