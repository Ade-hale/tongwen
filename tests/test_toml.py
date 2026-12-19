"""TOML handling via the standard library tomllib (Python 3.12)."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tongwen.core import doctor, validate_config


def write(root: Path, rel: str, text: str) -> Path:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


class TomlTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_valid_codex_config_and_config_validate(self):
        write(self.root, ".codex/config.toml",
              'model = "gpt-x"\n[mcp_servers.docs]\ncommand = "docs"\n')
        cfg = write(self.root, "cfg.toml",
                    'source = "AGENTS.md"\nstrict = true\ntargets = ["CLAUDE.md"]\n')
        _, findings = doctor(self.root)
        self.assertNotIn("bad-toml", {f.code for f in findings})
        self.assertEqual(validate_config(cfg)[0].code, "valid")

    def test_bad_toml_clean_finding(self):
        write(self.root, ".codex/config.toml", "a = [\n")
        cfg = write(self.root, "cfg.toml", 'strict = "unterminated\n')
        _, findings = doctor(self.root)
        self.assertIn("bad-toml", {f.code for f in findings})
        self.assertEqual(validate_config(cfg)[0].code, "bad-toml")

    def test_locked_key_detected(self):
        cfg = write(self.root, "cfg.toml", "sync-secrets = true\n")
        self.assertIn("locked-key", {f.code for f in validate_config(cfg)})


if __name__ == "__main__":
    unittest.main()
