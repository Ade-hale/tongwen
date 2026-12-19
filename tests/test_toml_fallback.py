"""Python 3.10 has no tomllib; the fallback parser must carry config checks."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tongwen import core
from tongwen.core import _TomlDecodeError, _parse_toml_fallback, doctor, validate_config


def write(root: Path, rel: str, text: str) -> Path:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


class FallbackParserTests(unittest.TestCase):
    def test_codex_shaped_config(self):
        data = _parse_toml_fallback(
            '# comment\n'
            'model = "gpt-x"\n'
            'approval_policy = "on-request"\n'
            'sandbox = true\n'
            'retries = 3\n'
            'temperature = 0.5\n'
            'writable = ["/tmp", "/home/u"]\n'
            '\n[mcp_servers.docs]\n'
            'command = "docs-server"\n'
            'args = ["--port", "8080"]\n'
            '\n[profiles.fast]\n'
            'model = "gpt-mini"\n'
        )
        self.assertEqual(data["model"], "gpt-x")
        self.assertIs(data["sandbox"], True)
        self.assertEqual(data["retries"], 3)
        self.assertEqual(data["temperature"], 0.5)
        self.assertEqual(data["writable"], ["/tmp", "/home/u"])
        self.assertEqual(data["mcp_servers"]["docs"]["args"], ["--port", "8080"])
        self.assertEqual(data["profiles"]["fast"]["model"], "gpt-mini")

    def test_nested_and_dotted_and_array_of_tables(self):
        data = _parse_toml_fallback(
            'a.b.c = 1\n'
            '[tool]\n'
            'name = \'literal\\path\'\n'
            '[[items]]\n'
            'id = 1\n'
            '[[items]]\n'
            'id = 2\n'
            'tags = [\n  "x", # trailing comment\n  "y",\n]\n'
        )
        self.assertEqual(data["a"]["b"]["c"], 1)
        self.assertEqual(data["tool"]["name"], "literal\\path")
        self.assertEqual([i["id"] for i in data["items"]], [1, 2])
        self.assertEqual(data["items"][1]["tags"], ["x", "y"])

    def test_escapes_and_inline_table(self):
        data = _parse_toml_fallback(
            'msg = "line\\nbreak \\"quoted\\""\n'
            'point = {x = 1, y = -2}\n'
            'hex = 0xFF\n'
        )
        self.assertEqual(data["msg"], 'line\nbreak "quoted"')
        self.assertEqual(data["point"], {"x": 1, "y": -2})
        self.assertEqual(data["hex"], 255)

    def test_bad_toml_rejected_cleanly(self):
        for bad in ("a = [\n", 'a = "unterminated\n', "a 1\n", "[table\na = 1\n",
                    "a = 1\na = 2\n", "a = tru\n", "= 1\n", "a = [1 2]\n",
                    "[t]\na = 1\n[t]\nb = 2\n", "a = 1 garbage\n"):
            with self.assertRaises(_TomlDecodeError, msg=bad):
                _parse_toml_fallback(bad)

    def test_empty_and_comment_only(self):
        self.assertEqual(_parse_toml_fallback(""), {})
        self.assertEqual(_parse_toml_fallback("# only a comment\n"), {})


class NoTomllibRuntimeTests(unittest.TestCase):
    """Simulate Python 3.10 by hiding tomllib from the core module."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_doctor_and_validate_without_tomllib(self):
        write(self.root, ".codex/config.toml",
              'model = "gpt-x"\n[mcp_servers.docs]\ncommand = "docs"\n')
        cfg = write(self.root, "cfg.toml",
                    'source = "AGENTS.md"\nstrict = true\ntargets = ["CLAUDE.md"]\n')
        with mock.patch.object(core, "tomllib", None):
            _, findings = doctor(self.root)
            self.assertNotIn("bad-toml", {f.code for f in findings})
            self.assertEqual(validate_config(cfg)[0].code, "valid")

    def test_bad_toml_still_clean_finding_without_tomllib(self):
        write(self.root, ".codex/config.toml", "a = [\n")
        cfg = write(self.root, "cfg.toml", 'strict = "unterminated\n')
        with mock.patch.object(core, "tomllib", None):
            _, findings = doctor(self.root)
            self.assertIn("bad-toml", {f.code for f in findings})
            self.assertEqual(validate_config(cfg)[0].code, "bad-toml")

    def test_locked_key_detected_without_tomllib(self):
        cfg = write(self.root, "cfg.toml", "sync-secrets = true\n")
        with mock.patch.object(core, "tomllib", None):
            self.assertIn("locked-key", {f.code for f in validate_config(cfg)})


if __name__ == "__main__":
    unittest.main()
