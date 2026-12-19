import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tongwen.cli import main
from tongwen.core import apply_plan, doctor, plan, validate_config


def write(root: Path, rel: str, text: str) -> Path:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


class DoctorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def codes(self):
        _, findings = doctor(self.root)
        return findings

    def test_empty_project(self):
        items, findings = doctor(self.root)
        self.assertEqual(items, [])
        self.assertEqual(findings[0].code, "empty")

    def test_inventory_multi_product(self):
        write(self.root, "AGENTS.md", "# Rules\n")
        write(self.root, "CLAUDE.md", "# Rules\n")
        write(self.root, ".codex/config.toml", 'model = "x"\n')
        write(self.root, ".mcp.json", '{"mcpServers": {}}')
        write(self.root, ".cursor/rules/style.mdc", "---\nalwaysApply: true\n---\nBe terse.\n")
        write(self.root, ".claude/skills/review/SKILL.md", "---\nname: review\ndescription: Review code\n---\n")
        items, findings = doctor(self.root)
        products = {i.product for i in items}
        self.assertTrue({"generic", "claude-code", "codex", "cursor"} <= products)
        self.assertFalse([f for f in findings if f.severity == "error"])

    def test_drift_and_rule_conflict(self):
        write(self.root, "AGENTS.md", "Never push to main.\n")
        write(self.root, "CLAUDE.md", "Always push to main.\n")
        codes = {f.code for f in self.codes()}
        self.assertIn("instruction-drift", codes)
        self.assertIn("rule-conflict", codes)

    def test_secret_reported_without_echo(self):
        secret = "sk-livevalue1234567890abcdef"
        write(self.root, ".mcp.json", json.dumps({"env": {"API_KEY": secret}}))
        findings = self.codes()
        secret_findings = [f for f in findings if f.code == "plaintext-secret"]
        self.assertTrue(secret_findings)
        for f in findings:
            self.assertNotIn(secret, f.message)
            self.assertNotIn("livevalue", f.message)

    def test_placeholder_not_flagged(self):
        write(self.root, "AGENTS.md", 'Set api_key = "${API_KEY}" in your env.\n')
        self.assertNotIn("plaintext-secret", {f.code for f in self.codes()})

    def test_permission_widening_warns(self):
        write(self.root, ".codex/config.toml", 'approval_policy = "never"\n')
        self.assertIn("permission-widening", {f.code for f in self.codes()})

    def test_bad_json_and_toml(self):
        write(self.root, ".mcp.json", "{not json")
        write(self.root, ".codex/config.toml", "a = [\n")
        codes = {f.code for f in self.codes()}
        self.assertIn("bad-json", codes)
        self.assertIn("bad-toml", codes)

    def test_duplicate_skill_and_broken_reference(self):
        write(self.root, ".claude/skills/a/SKILL.md", "---\nname: dup\ndescription: A\n---\nSee [guide](references/missing.md).\n")
        write(self.root, ".agents/skills/b/SKILL.md", "---\nname: dup\ndescription: B\n---\n")
        codes = {f.code for f in self.codes()}
        self.assertIn("duplicate-skill", codes)
        self.assertIn("broken-reference", codes)

    def test_broken_symlink(self):
        (self.root / "CLAUDE.md").symlink_to(self.root / "nope.md")
        self.assertIn("broken-symlink", {f.code for f in self.codes()})

    def test_dsh_inventoried_unverified(self):
        (self.root / ".dsh").mkdir()
        self.assertIn("unverified-format", {f.code for f in self.codes()})


class PlanTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_plan_create_and_dry_run_writes_nothing(self):
        write(self.root, "AGENTS.md", "# Rules\nBe terse.\n")
        actions = plan(self.root)
        self.assertEqual({a.kind for a in actions}, {"create"})
        self.assertEqual(main(["sync", str(self.root)]), 0)
        self.assertFalse((self.root / "CLAUDE.md").exists())

    def test_apply_creates_missing_with_manifest(self):
        write(self.root, "AGENTS.md", "# Rules\n")
        done = apply_plan(self.root, plan(self.root))
        self.assertIn("CLAUDE.md", done)
        self.assertTrue((self.root / ".cursor/rules/agents.mdc").exists())
        manifests = list((self.root / ".tongwen-backup").glob("*/applied.json"))
        self.assertEqual(len(manifests), 1)

    def test_conflict_never_overwritten(self):
        write(self.root, "AGENTS.md", "# New\n")
        write(self.root, "CLAUDE.md", "# Handwritten\n")
        actions = plan(self.root)
        conflict = [a for a in actions if a.target == "CLAUDE.md"][0]
        self.assertEqual(conflict.kind, "conflict")
        apply_plan(self.root, actions)
        self.assertEqual((self.root / "CLAUDE.md").read_text(), "# Handwritten\n")

    def test_identical_is_noop(self):
        write(self.root, "AGENTS.md", "# Rules\n")
        write(self.root, "CLAUDE.md", "# Rules\n")
        kinds = {a.target: a.kind for a in plan(self.root)}
        self.assertEqual(kinds["CLAUDE.md"], "noop")

    def test_secret_in_source_locks_sync(self):
        write(self.root, "AGENTS.md", 'api_key = "livevalue1234567890"\n')
        actions = plan(self.root)
        self.assertEqual(actions[0].kind, "locked")
        self.assertEqual(apply_plan(self.root, actions), [])

    def test_missing_source_locked(self):
        self.assertEqual(plan(self.root)[0].kind, "locked")


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_valid_config(self):
        p = write(self.root, "cfg.toml", 'source = "AGENTS.md"\nstrict = true\n')
        self.assertEqual(validate_config(p)[0].code, "valid")

    def test_locked_key_rejected_variants(self):
        for key in ("sync_secrets", "sync-secrets", "OVERWRITE_CONFLICTS", "force"):
            p = write(self.root, "cfg.toml", f"{key} = true\n")
            self.assertIn("locked-key", {f.code for f in validate_config(p)}, key)

    def test_unknown_key_warns_and_bad_type_errors(self):
        p = write(self.root, "cfg.toml", 'mystery = 1\nstrict = "yes"\n')
        codes = {f.code for f in validate_config(p)}
        self.assertIn("unknown-key", codes)
        self.assertIn("bad-type", codes)

    def test_bad_toml_and_missing(self):
        p = write(self.root, "cfg.toml", "a = [\n")
        self.assertEqual(validate_config(p)[0].code, "bad-toml")
        self.assertEqual(validate_config(self.root / "nope.toml")[0].code, "missing")


if __name__ == "__main__":
    unittest.main()
