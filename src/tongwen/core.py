from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from dataclasses import asdict, dataclass, field

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10: use the built-in fallback parser below
    tomllib = None  # type: ignore[assignment]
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


class _TomlDecodeError(ValueError):
    """Raised for invalid TOML on every supported Python version."""


class _TomlFallbackParser:
    """Minimal TOML parser for Python 3.10, where tomllib does not exist.

    Covers the shapes agent config files actually use: table and
    array-of-table headers, dotted keys, basic/literal (incl. multiline)
    strings, booleans, numbers, arrays and inline tables. Anything else
    raises _TomlDecodeError so callers report a clean bad-toml finding
    instead of crashing.
    """

    _BARE_KEY = re.compile(r"[A-Za-z0-9_-]+")
    _NUMBER = re.compile(
        r"[+-]?(?:0[xX][0-9A-Fa-f_]+|0[oO][0-7_]+|0[bB][01_]+|"
        r"(?:\d[\d_]*)?(?:\.\d[\d_]*)?(?:[eE][+-]?\d[\d_]*)?|inf|nan)")
    _DATE = re.compile(r"\d{4}-\d{2}-\d{2}(?:[Tt ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:[Zz]|[+-]\d{2}:\d{2})?)?"
                       r"|\d{2}:\d{2}:\d{2}(?:\.\d+)?")

    def __init__(self, text: str) -> None:
        self.text = text
        self.pos = 0
        self.root: dict = {}
        self.current = self.root
        self.defined_tables: set[tuple] = set()

    def error(self, msg: str) -> _TomlDecodeError:
        line = self.text.count("\n", 0, self.pos) + 1
        return _TomlDecodeError(f"{msg} (line {line})")

    def peek(self) -> str:
        return self.text[self.pos] if self.pos < len(self.text) else ""

    def skip_ws_comments_newlines(self) -> None:
        while self.pos < len(self.text):
            ch = self.text[self.pos]
            if ch in " \t\r\n":
                self.pos += 1
            elif ch == "#":
                while self.pos < len(self.text) and self.text[self.pos] != "\n":
                    self.pos += 1
            else:
                return

    def skip_inline_ws(self) -> None:
        while self.peek() in (" ", "\t"):
            self.pos += 1

    def expect(self, ch: str) -> None:
        if self.peek() != ch:
            raise self.error(f"expected {ch!r}")
        self.pos += 1

    def parse(self) -> dict:
        while True:
            self.skip_ws_comments_newlines()
            if self.pos >= len(self.text):
                return self.root
            if self.peek() == "[":
                self.parse_header()
            else:
                self.parse_keyval(self.current)
            self.end_of_line()

    def end_of_line(self) -> None:
        self.skip_inline_ws()
        if self.peek() == "#":
            while self.pos < len(self.text) and self.text[self.pos] != "\n":
                self.pos += 1
        if self.pos < len(self.text) and self.text[self.pos] not in "\r\n":
            raise self.error("unexpected trailing characters")

    def parse_key(self) -> list[str]:
        parts = []
        while True:
            self.skip_inline_ws()
            ch = self.peek()
            if ch in ("\"", "'"):
                parts.append(self.parse_string())
            else:
                m = self._BARE_KEY.match(self.text, self.pos)
                if not m:
                    raise self.error("expected a key")
                parts.append(m.group(0))
                self.pos = m.end()
            self.skip_inline_ws()
            if self.peek() == ".":
                self.pos += 1
                continue
            return parts

    def descend(self, parts: list[str], create_list: bool = False) -> dict:
        node = self.root
        for i, part in enumerate(parts):
            last = i == len(parts) - 1
            existing = node.get(part)
            if last and create_list:
                if existing is None:
                    existing = []
                    node[part] = existing
                if not isinstance(existing, list):
                    raise self.error(f"'{part}' is not an array of tables")
                existing.append({})
                return existing[-1]
            if existing is None:
                existing = {}
                node[part] = existing
            if isinstance(existing, list):
                if not existing or not isinstance(existing[-1], dict):
                    raise self.error(f"'{part}' is not a table")
                existing = existing[-1]
            if not isinstance(existing, dict):
                raise self.error(f"'{part}' is not a table")
            node = existing
        return node

    def parse_header(self) -> None:
        self.expect("[")
        is_array = self.peek() == "["
        if is_array:
            self.pos += 1
        parts = self.parse_key()
        self.skip_inline_ws()
        self.expect("]")
        if is_array:
            self.expect("]")
            self.current = self.descend(parts, create_list=True)
        else:
            marker = tuple(parts)
            if marker in self.defined_tables:
                raise self.error(f"duplicate table '{'.'.join(parts)}'")
            self.defined_tables.add(marker)
            self.current = self.descend(parts)

    def parse_keyval(self, table: dict) -> None:
        parts = self.parse_key()
        self.skip_inline_ws()
        self.expect("=")
        self.skip_inline_ws()
        value = self.parse_value()
        node = table
        for part in parts[:-1]:
            existing = node.get(part)
            if existing is None:
                existing = {}
                node[part] = existing
            if not isinstance(existing, dict):
                raise self.error(f"'{part}' is not a table")
            node = existing
        if parts[-1] in node:
            raise self.error(f"duplicate key '{parts[-1]}'")
        node[parts[-1]] = value

    def parse_value(self):
        ch = self.peek()
        if ch in ("\"", "'"):
            return self.parse_string()
        if ch == "[":
            return self.parse_array()
        if ch == "{":
            return self.parse_inline_table()
        for word, val in (("true", True), ("false", False)):
            if self.text.startswith(word, self.pos):
                end = self.pos + len(word)
                if end >= len(self.text) or not (self.text[end].isalnum() or self.text[end] == "_"):
                    self.pos = end
                    return val
        m = self._DATE.match(self.text, self.pos)
        if m and ("-" in m.group(0) or ":" in m.group(0)):
            self.pos = m.end()
            return m.group(0)  # dates kept as text; config checks never use them
        m = self._NUMBER.match(self.text, self.pos)
        if m and m.group(0) not in ("", "+", "-"):
            raw = m.group(0)
            self.pos = m.end()
            return self._number(raw)
        raise self.error("expected a value")

    def _number(self, raw: str):
        cleaned = raw.replace("_", "")
        try:
            sign = 1
            body = cleaned
            if body[:1] in "+-":
                sign = -1 if body[0] == "-" else 1
                body = body[1:]
            if body.lower().startswith("0x"):
                return sign * int(body, 16)
            if body.lower().startswith("0o"):
                return sign * int(body, 8)
            if body.lower().startswith("0b"):
                return sign * int(body, 2)
            if any(c in body for c in ".eE") or body in ("inf", "nan"):
                return sign * float(body)
            return sign * int(body)
        except ValueError:
            raise self.error(f"invalid number {raw!r}")

    def parse_string(self) -> str:
        quote = self.peek()
        triple = self.text.startswith(quote * 3, self.pos)
        if triple:
            self.pos += 3
            if self.peek() == "\n":
                self.pos += 1
            end = self.text.find(quote * 3, self.pos)
            if end < 0:
                raise self.error("unterminated string")
            raw = self.text[self.pos:end]
            self.pos = end + 3
            return self._unescape(raw) if quote == '"' else raw
        self.pos += 1
        out = []
        while True:
            ch = self.peek()
            if ch == "" or ch == "\n":
                raise self.error("unterminated string")
            if ch == quote:
                self.pos += 1
                raw = "".join(out)
                return self._unescape(raw) if quote == '"' else raw
            if quote == '"' and ch == "\\":
                out.append(self.text[self.pos:self.pos + 2])
                self.pos += 2
            else:
                out.append(ch)
                self.pos += 1

    def _unescape(self, raw: str) -> str:
        escapes = {"n": "\n", "t": "\t", "r": "\r", '"': '"', "\\": "\\",
                   "b": "\b", "f": "\f", "e": "\x1b"}
        out = []
        i = 0
        while i < len(raw):
            ch = raw[i]
            if ch != "\\":
                out.append(ch)
                i += 1
                continue
            if i + 1 >= len(raw):
                raise self.error("dangling escape in string")
            nxt = raw[i + 1]
            if nxt in escapes:
                out.append(escapes[nxt])
                i += 2
            elif nxt == "u":
                out.append(chr(int(raw[i + 2:i + 6], 16)))
                i += 6
            elif nxt == "U":
                out.append(chr(int(raw[i + 2:i + 10], 16)))
                i += 10
            elif nxt in " \t\r\n":  # line-ending backslash in multiline strings
                i += 1
                while i < len(raw) and raw[i] in " \t\r\n":
                    i += 1
            else:
                raise self.error(f"invalid escape \\{nxt}")
        return "".join(out)

    def parse_array(self) -> list:
        self.expect("[")
        out = []
        while True:
            self.skip_ws_comments_newlines()
            if self.peek() == "]":
                self.pos += 1
                return out
            if self.pos >= len(self.text):
                raise self.error("unterminated array")
            out.append(self.parse_value())
            self.skip_ws_comments_newlines()
            if self.peek() == ",":
                self.pos += 1
            elif self.peek() != "]":
                raise self.error("expected ',' or ']' in array")

    def parse_inline_table(self) -> dict:
        self.expect("{")
        out: dict = {}
        self.skip_inline_ws()
        if self.peek() == "}":
            self.pos += 1
            return out
        while True:
            self.parse_keyval(out)
            self.skip_inline_ws()
            if self.peek() == ",":
                self.pos += 1
                self.skip_inline_ws()
            elif self.peek() == "}":
                self.pos += 1
                return out
            else:
                raise self.error("expected ',' or '}' in inline table")


def _parse_toml_fallback(text: str) -> dict:
    return _TomlFallbackParser(text).parse()


def _loads_toml(text: str) -> dict:
    if tomllib is not None:
        try:
            return tomllib.loads(text)
        except tomllib.TOMLDecodeError as exc:
            raise _TomlDecodeError(str(exc)) from exc
    return _parse_toml_fallback(text)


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
                _loads_toml(text)
            except _TomlDecodeError:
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
        data = _loads_toml(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return [Finding("error", "missing", "Config file does not exist.", str(path))]
    except _TomlDecodeError:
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
