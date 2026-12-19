import io
import json
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tongwen.cli import main
from tongwen.core import apply_plan, doctor, plan, validate_config


def write(root: Path, rel: str, text: str) -> Path:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


class RealisticTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def codes(self):
        return {f.code for f in doctor(self.root)[1]}

    def test_realistic_multi_product_green(self):
        write(self.root, "AGENTS.md", "# Rules\nNever push without approval.\n")
        write(self.root, "CLAUDE.md", "# Rules\nNever push without approval.\n")
        write(self.root, ".codex/config.toml", 'model = "gpt-x"\napproval_policy = "on-request"\n')
        write(self.root, ".mcp.json", json.dumps({"mcpServers": {"docs": {"command": "docs-mcp"}}}))
        write(self.root, ".cursor/rules/style.mdc", "---\nalwaysApply: true\n---\nBe terse.\n")
        write(self.root, ".claude/skills/review/SKILL.md", "---\nname: review\ndescription: Review code\n---\n")
        write(self.root, ".agents/skills/deploy/SKILL.md", "---\nname: deploy\ndescription: Deploy\n---\n")
        items, findings = doctor(self.root)
        self.assertGreaterEqual(len(items), 7)
        self.assertEqual([f for f in findings if f.severity in ("error", "warn")], [])
        self.assertEqual(main(["doctor", str(self.root)]), 0)

    def test_whitespace_only_difference_is_not_drift(self):
        write(self.root, "AGENTS.md", "# Rules\n\nBe   terse.\n")
        write(self.root, "CLAUDE.md", "# Rules Be terse.\n")
        self.assertNotIn("instruction-drift", self.codes())

    def test_same_polarity_no_conflict_chinese_conflict(self):
        write(self.root, "AGENTS.md", "Never push to main.\n禁止 直接推送主干。\n")
        write(self.root, "CLAUDE.md", "Never push to main.\n必须 直接推送主干。\n")
        conflicts = [f for f in doctor(self.root)[1] if f.code == "rule-conflict"]
        self.assertEqual(len(conflicts), 1)

    def test_secret_in_cursor_rule_not_echoed(self):
        secret = "sk-cursorsecret1234567890"
        write(self.root, ".cursor/rules/x.mdc", f"---\nalwaysApply: true\n---\nkey {secret}\n")
        findings = doctor(self.root)[1]
        self.assertIn("plaintext-secret", {f.code for f in findings})
        for f in findings:
            self.assertNotIn("cursorsecret", f.message)

    def test_placeholder_variants_not_flagged(self):
        write(self.root, "AGENTS.md",
              'api_key = "your-api-key-here"\ntoken = "changeme-please-now"\n'
              'secret = "${MY_SECRET}"\npassword = "example-password-1"\n')
        self.assertNotIn("plaintext-secret", self.codes())

    def test_apply_then_replan_is_noop(self):
        write(self.root, "AGENTS.md", "# Rules\n")
        apply_plan(self.root, plan(self.root))
        kinds = {a.target: a.kind for a in plan(self.root)}
        self.assertEqual(set(kinds.values()), {"noop"})
        self.assertEqual(apply_plan(self.root, plan(self.root)), [])

    def test_raced_creation_not_overwritten(self):
        write(self.root, "AGENTS.md", "# Rules\n")
        actions = plan(self.root)
        write(self.root, "CLAUDE.md", "# Raced\n")
        done = apply_plan(self.root, actions)
        self.assertNotIn("CLAUDE.md", done)
        self.assertEqual((self.root / "CLAUDE.md").read_text(), "# Raced\n")

    def test_exit_code_matrix(self):
        write(self.root, "AGENTS.md", "# Rules\n")
        self.assertEqual(main(["doctor", str(self.root)]), 0)
        self.assertEqual(main(["plan", str(self.root)]), 0)
        write(self.root, ".mcp.json", '{"k": "sk-livevalue1234567890ab"}')
        self.assertEqual(main(["doctor", str(self.root)]), 1)
        empty = Path(self.tmp.name) / "empty"
        empty.mkdir()
        self.assertEqual(main(["plan", str(empty)]), 1)  # missing source locked
        cfg = write(self.root, "cfg.toml", "force = true\n")
        self.assertEqual(main(["config", "validate", str(cfg)]), 1)
        cfg2 = write(self.root, "cfg2.toml", "strict = true\n")
        self.assertEqual(main(["config", "validate", str(cfg2)]), 0)

    def test_doctor_json_machine_readable(self):
        write(self.root, "AGENTS.md", "# Rules\n")
        buf = io.StringIO()
        with redirect_stdout(buf):
            self.assertEqual(main(["doctor", "--json", str(self.root)]), 0)
        data = json.loads(buf.getvalue())
        self.assertEqual(data["items"][0]["path"], "AGENTS.md")

    def test_config_targets_bad_type(self):
        p = write(self.root, "cfg.toml", 'targets = "CLAUDE.md"\n')
        self.assertIn("bad-type", {f.code for f in validate_config(p)})

    def test_200_skills_performance(self):
        for i in range(200):
            write(self.root, f".agents/skills/s{i}/SKILL.md",
                  f"---\nname: skill-{i}\ndescription: Skill {i}\n---\nBody.\n")
        start = time.monotonic()
        items, findings = doctor(self.root)
        elapsed = time.monotonic() - start
        self.assertEqual(len([i for i in items if i.kind == "skill"]), 200)
        self.assertLess(elapsed, 10.0)


if __name__ == "__main__":
    unittest.main()
