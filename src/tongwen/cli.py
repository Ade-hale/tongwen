from __future__ import annotations

import argparse
import difflib
import json
import sys
from pathlib import Path

from .core import apply_plan, doctor, plan, report_dict, validate_config


def _print_findings(findings) -> None:
    for f in findings:
        loc = f" [{f.path}]" if f.path else ""
        print(f"{f.severity.upper():5} {f.code}{loc}: {f.message}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="tongwen",
        description="Cross-agent configuration doctor: read-only audit first, "
                    "dry-run sync plan by default, --apply only creates missing files.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("doctor", help="Read-only audit of agent configuration in a project")
    p.add_argument("root", nargs="?", default=".")
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("plan", help="Show the sync plan (dry-run diff preview, writes nothing)")
    p.add_argument("root", nargs="?", default=".")
    p.add_argument("--source", default="AGENTS.md")

    p = sub.add_parser("sync", help="Dry-run by default; --apply creates missing targets only")
    p.add_argument("root", nargs="?", default=".")
    p.add_argument("--source", default="AGENTS.md")
    p.add_argument("--apply", action="store_true",
                   help="Actually create missing target files (conflicts are still never overwritten)")

    p = sub.add_parser("config", help="Validate a configuration file")
    cfg = p.add_subparsers(dest="cfg_cmd", required=True)
    pv = cfg.add_parser("validate")
    pv.add_argument("file")

    args = parser.parse_args(argv)

    if args.cmd == "doctor":
        items, findings = doctor(Path(args.root))
        if args.json:
            print(json.dumps(report_dict(items, findings), ensure_ascii=False, indent=2))
        else:
            print(f"Configuration inventory ({len(items)}):")
            for it in items:
                print(f"  {it.product:12} {it.kind:14} {it.path}" + (f"  ({it.name})" if it.name else ""))
            _print_findings(findings)
        return 1 if any(f.severity == "error" for f in findings) else 0

    if args.cmd in ("plan", "sync"):
        root = Path(args.root)
        actions = plan(root, args.source)
        for a in actions:
            print(f"{a.kind.upper():8} {a.target}: {a.reason}")
            if a.kind == "create":
                diff = difflib.unified_diff([], a.content.splitlines(),
                                            fromfile="/dev/null", tofile=a.target, lineterm="")
                for line in list(diff)[:40]:
                    print(f"    {line}")
        if args.cmd == "sync" and args.apply:
            done = apply_plan(root, actions)
            print(f"Applied: created {done or 'nothing'} "
                  f"(backup manifest under .tongwen-backup/ when files were created).")
        elif args.cmd == "sync":
            print("Dry-run only; nothing written. Re-run with --apply to create missing files.")
        return 1 if any(a.kind == "locked" for a in actions) else 0

    if args.cmd == "config" and args.cfg_cmd == "validate":
        findings = validate_config(Path(args.file))
        _print_findings(findings)
        return 1 if any(f.severity == "error" for f in findings) else 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
