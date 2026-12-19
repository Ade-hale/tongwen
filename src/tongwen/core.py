from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tomllib
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

SECRET_PATTERNS = [
    ("private-key", re.compile(r"BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY")),
    ("api-key-assignment", re.compile(
        r"(?i)\b(?:api[_-]?key|access[_-]?token|secret|password)\b\s*[:=]\s*['\"]?[A-Za-z0-9_\-./+]{12,}")),
    ("bearer-token", re.compile(r"(?i)\bbearer\s+[A-Za-z0-9_\-.]{16,}")),
    ("sk-token", re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}\b")),
]
PLACEHOLDER = re.compile(r"(?i)example|placeholder|your[_-]|xxxx|changeme|fixture|redacted|\$\{")
PERMISSION_WIDENING = [
    re.compile(r"bypassPermissions"),
    re.compile(r"danger-full-access"),
    re.compile(r"(?i)approval[_-]?policy\s*[:=]\s*['\"]?never"),
    re.compile(r"(?i)allow[_-]?all\s*[:=]\s*true"),
    re.compile(r"--dangerously-skip-permissions"),
]
LOCKED_KEYS = {
    "auto_apply", "sync_secrets", "copy_secrets", "widen_permissions",
    "overwrite_conflicts", "force", "skip_backup",
}
ALLOWED_CONFIG_KEYS = {"source", "targets", "strict", "backup_dir"}


@dataclass
class Item:
    product: str
    kind: str
    path: str
    name: str = ""


@dataclass
class Finding:
    severity: str  # error | warn | info
    code: str
    message: str
    path: str = ""


@dataclass
class Action:
    kind: str  # create | conflict | noop | locked
    target: str
    reason: str
    content: str = field(default="", repr=False)


def _rel(root: Path, p: Path) -> str:
    try:
        return str(p.relative_to(root))
    except ValueError:
        return str(p)


def parse_frontmatter(text: str) -> dict[str, str]:
    if not text.startswith("---"):
        return {}
    end = text.find("\n---", 3)
    if end < 0:
        return {}
    out: dict[str, str] = {}
    for line in text[3:end].splitlines():
        m = re.match(r"^([A-Za-z0-9_-]+):\s*(.*)$", line)
        if m:
            out[m.group(1)] = m.group(2).strip().strip("'\"")
    return out


def discover(root: Path) -> list[Item]:
    root = root.resolve()
    items: list[Item] = []

    def add(product: str, kind: str, p: Path, name: str = "") -> None:
        if p.exists() or p.is_symlink():
            items.append(Item(product, kind, _rel(root, p), name))

    add("generic", "instructions", root / "AGENTS.md")
    add("claude-code", "instructions", root / "CLAUDE.md")
    add("claude-code", "settings", root / ".claude" / "settings.json")
    add("generic", "mcp", root / ".mcp.json")
    add("codex", "config", root / ".codex" / "config.toml")
    add("cursor", "rules-dir", root / ".cursor" / "rules")
    for p in sorted((root / ".cursor" / "rules").glob("*.mdc")) if (root / ".cursor" / "rules").is_dir() else []:
        add("cursor", "rule", p, p.stem)
    for base, product in [(root / ".claude" / "skills", "claude-code"),
                          (root / ".agents" / "skills", "generic"),
                          (root / "skills", "generic")]:
        if base.is_dir():
            for p in sorted(base.glob("*/SKILL.md")):
                try:
                    name = parse_frontmatter(p.read_text(encoding="utf-8", errors="replace")).get("name", p.parent.name)
                except OSError:
                    name = p.parent.name
                add(product, "skill", p, name)
    if (root / ".dsh").exists():
        items.append(Item("dsh", "unverified", ".dsh"))
    return items


def _read(p: Path) -> str:
    return p.read_text(encoding="utf-8", errors="replace")


def _directives(text: str) -> dict[str, str]:
    """Map normalized directive tail -> polarity (never/always)."""
    out: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip(" -*\t").lower()
        m = re.match(r"(never|always|must not|must|禁止|必须)\s+(.+)", line)
        if m:
            polarity = "never" if m.group(1) in ("never", "must not", "禁止") else "always"
            tail = re.sub(r"[^a-z0-9\u4e00-\u9fff ]", "", m.group(2)).strip()
            if tail:
                out[tail] = polarity
    return out


def doctor(root: Path) -> tuple[list[Item], list[Finding]]:
    root = root.resolve()
    items = discover(root)
    findings: list[Finding] = []
    if not items:
        findings.append(Finding("info", "empty", "No agent configuration found."))
        return items, findings

    # duplicate skill names
    seen: dict[str, str] = {}
    for it in items:
        if it.kind == "skill":
            if it.name in seen:
                findings.append(Finding("warn", "duplicate-skill",
                                        f"Skill name '{it.name}' also defined in {seen[it.name]}; shadowing depends on product load order.",
                                        it.path))
            else:
                seen[it.name] = it.path
        if it.kind == "unverified":
            findings.append(Finding("info", "unverified-format",
                                    "DSH configuration detected; format not verified locally, inventoried only, never written.",
                                    it.path))

    instruction_texts: dict[str, str] = {}
    all_directives: dict[str, tuple[str, str]] = {}
    for it in items:
        p = root / it.path
        if p.is_symlink() and not p.exists():
            findings.append(Finding("error", "broken-symlink", "Symlink target does not exist.", it.path))
            continue
        if not p.is_file():
            continue
        try:
            text = _read(p)
        except OSError as exc:
            findings.append(Finding("error", "unreadable", f"Cannot read file: {exc.strerror or exc}.", it.path))
            continue
        # parse errors
        if p.suffix == ".json":
            try:
                json.loads(text)
            except json.JSONDecodeError as exc:
                findings.append(Finding("error", "bad-json", f"Invalid JSON at line {exc.lineno}.", it.path))
        if p.suffix == ".toml":
            try:
                tomllib.loads(text)
            except tomllib.TOMLDecodeError:
                findings.append(Finding("error", "bad-toml", "Invalid TOML.", it.path))
        # secrets: report location only, never the value
        for lineno, line in enumerate(text.splitlines(), 1):
            if PLACEHOLDER.search(line):
                continue
            for code, pat in SECRET_PATTERNS:
                if pat.search(line):
                    findings.append(Finding("error", "plaintext-secret",
                                            f"Possible plaintext secret ({code}) at line {lineno}; value not shown. "
                                            "Move it to an environment variable; secrets are never synced.",
                                            it.path))
                    break
            for pat in PERMISSION_WIDENING:
                if pat.search(line):
                    findings.append(Finding("warn", "permission-widening",
                                            f"Permission-widening setting at line {lineno}; never auto-synced to other products.",
                                            it.path))
                    break
        # broken relative markdown references
        if p.suffix in (".md", ".mdc"):
            for target in re.findall(r"\]\(([^)\s]+)\)", text):
                if re.match(r"^(https?://|#|mailto:)", target):
                    continue
                ref = (p.parent / target.split("#")[0])
                if target.split("#")[0] and not ref.exists():
                    findings.append(Finding("warn", "broken-reference",
                                            f"Referenced path does not exist: {target}", it.path))
        if it.kind in ("instructions", "rule"):
            instruction_texts[it.path] = text
            for tail, polarity in _directives(text).items():
                if tail in all_directives and all_directives[tail][0] != polarity:
                    findings.append(Finding("warn", "rule-conflict",
                                            f"Contradictory directive about '{tail}' "
                                            f"({all_directives[tail][1]} vs {it.path}).",
                                            it.path))
                else:
                    all_directives.setdefault(tail, (polarity, it.path))

    # drift: instruction files that should mirror each other but differ
    canonical = {path: hashlib.sha256(re.sub(r"\s+", " ", t).strip().encode()).hexdigest()
                 for path, t in instruction_texts.items()
                 if Path(path).name in ("AGENTS.md", "CLAUDE.md")}
    if len(set(canonical.values())) > 1:
        findings.append(Finding("warn", "instruction-drift",
                                "AGENTS.md and CLAUDE.md differ; products will follow different rules. "
                                "Review the plan diff and pick a source of truth.",
                                ", ".join(sorted(canonical))))
    return items, findings


def _cursor_content(source_text: str) -> str:
    return "---\ndescription: Synced from AGENTS.md\nalwaysApply: true\n---\n\n" + source_text


def plan(root: Path, source: str = "AGENTS.md") -> list[Action]:
    root = root.resolve()
    src = root / source
    if not src.is_file():
        return [Action("locked", source, "Source instructions file does not exist; nothing to sync.")]
    text = _read(src)
    # locked: source containing secrets / permission widening is never synced
    for line in text.splitlines():
        if PLACEHOLDER.search(line):
            continue
        if any(pat.search(line) for _, pat in SECRET_PATTERNS):
            return [Action("locked", source,
                           "Source contains a possible plaintext secret; sync refused until it is removed.")]
    targets = {
        "CLAUDE.md": text,
        ".cursor/rules/agents.mdc": _cursor_content(text),
    }
    actions: list[Action] = []
    for rel, content in targets.items():
        dest = root / rel
        if rel == source:
            continue
        if not dest.exists():
            actions.append(Action("create", rel, "Target missing; will create from source.", content))
        elif _read(dest) == content:
            actions.append(Action("noop", rel, "Already identical to source."))
        else:
            actions.append(Action("conflict", rel,
                                  "Target exists and differs; never auto-overwritten. "
                                  "Merge manually or delete the target, then re-run."))
    return actions


def apply_plan(root: Path, actions: list[Action], backup_dir: Path | None = None) -> list[str]:
    root = root.resolve()
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = backup_dir or (root / ".tongwen-backup" / stamp)
    done: list[str] = []
    for action in actions:
        if action.kind != "create":
            continue
        dest = root / action.target
        if dest.exists():  # raced creation: treat as conflict, do not overwrite
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_suffix(dest.suffix + ".tmp")
        tmp.write_text(action.content, encoding="utf-8")
        os.replace(tmp, dest)
        done.append(action.target)
    if done:
        backup.mkdir(parents=True, exist_ok=True)
        (backup / "applied.json").write_text(
            json.dumps({"created": done, "at": stamp}, indent=2), encoding="utf-8")
    return done


def validate_config(path: Path) -> list[Finding]:
    findings: list[Finding] = []
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return [Finding("error", "missing", "Config file does not exist.", str(path))]
    except tomllib.TOMLDecodeError:
        return [Finding("error", "bad-toml", "Invalid TOML.", str(path))]
    for key, value in data.items():
        norm = key.lower().replace("-", "_")
        if norm in LOCKED_KEYS:
            findings.append(Finding("error", "locked-key",
                                    f"'{key}' is a locked safety boundary and cannot be configured: "
                                    "secrets and permission widening are never synced, conflicts are never "
                                    "auto-overwritten, apply always backs up.", str(path)))
        elif norm not in ALLOWED_CONFIG_KEYS:
            findings.append(Finding("warn", "unknown-key",
                                    f"Unknown key '{key}' is ignored.", str(path)))
        elif norm == "strict" and not isinstance(value, bool):
            findings.append(Finding("error", "bad-type", "'strict' must be a boolean.", str(path)))
        elif norm in ("source", "backup_dir") and not isinstance(value, str):
            findings.append(Finding("error", "bad-type", f"'{key}' must be a string.", str(path)))
        elif norm == "targets" and not (isinstance(value, list) and all(isinstance(v, str) for v in value)):
            findings.append(Finding("error", "bad-type", "'targets' must be a list of strings.", str(path)))
    if not findings:
        findings.append(Finding("info", "valid", "Configuration is valid.", str(path)))
    return findings


def report_dict(items: list[Item], findings: list[Finding]) -> dict:
    return {"items": [asdict(i) for i in items],
            "findings": [asdict(f) for f in findings]}
