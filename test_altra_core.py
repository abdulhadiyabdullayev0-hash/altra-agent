"""Local tests for Stage 1 registry; no network calls or external writes."""
import importlib.util
import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path

CORE_PATH = Path(__file__).parent / "modules" / "altra_core.py"
spec = importlib.util.spec_from_file_location("altra_core", CORE_PATH)
core = importlib.util.module_from_spec(spec)
import sys
sys.modules[spec.name] = core
spec.loader.exec_module(core)


class FakeBot:
    def __init__(self):
        self.TOOLS = []
        self.GITHUB_SCHEMAS = []
        self.RAILWAY_SCHEMAS = []
        self.EXTRA_SCHEMAS = []
        self.GOOGLE_SCHEMAS = []
        self.called = []
    def _run_tool_raw(self, name, args, chat_id, user_id):
        self.called.append((name, args, chat_id, user_id))
        return "ok"


def schema(name):
    return {"type": "function", "function": {"name": name,
            "parameters": {"type": "object", "properties": {}}}}


class CoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        core.AUDIT_PATH = Path(self.tmp.name) / "audit.jsonl"
        core.LOCK_PATH = Path(self.tmp.name) / "lock"
        self.bot = FakeBot()
        names = [f"tool_{i}" for i in range(59)] + ["repo_write", "http_request", "run_command", "browser_run"]
        self.bot.TOOLS = [schema(n) for n in names[:45]]
        self.bot.GITHUB_SCHEMAS = [schema(n) for n in names[45:56]]
        self.bot.RAILWAY_SCHEMAS = [schema(n) for n in names[56:]]
        self.bot.EXTRA_SCHEMAS = []
        self.bot.GOOGLE_SCHEMAS = []
        core.initialize(self.bot)
    def tearDown(self):
        self.tmp.cleanup()
    def test_registry_all_63(self):
        self.assertEqual(len(core.registry()), 63)
        self.assertEqual(set(core.registry()), core.expected_tool_names(self.bot))
    def test_handler_integration(self):
        self.assertEqual(core.dispatch("tool_0", {"x": 1}, bot_module=self.bot), "ok")
        self.assertEqual(self.bot.called[-1][0], "tool_0")
    def test_external_mcp_denied(self):
        self.assertEqual(core.dispatch("http_request", {}, source="mcp"), "Ruxsat rad etildi.")
    def test_write_mcp_denied(self):
        self.assertEqual(core.dispatch("repo_write", {}, source="mcp"), "Ruxsat rad etildi.")
    def test_sensitive_tool_denied(self):
        self.assertEqual(core.dispatch("run_command", {}, source="telegram"), "Ruxsat rad etildi.")
    def test_secret_redaction(self):
        value = "Authorization: Bearer ghp_" + "A" * 30
        safe = core.redact(value)
        self.assertNotIn("ghp_", safe)
        self.assertIn("REDACTED", safe)
    def test_audit_omits_arguments(self):
        core.dispatch("tool_0", {"password": "do-not-log"}, bot_module=self.bot)
        text = core.AUDIT_PATH.read_text()
        row = json.loads(text.splitlines()[-1])
        self.assertNotIn("do-not-log", text)
        self.assertNotIn("args", row)
    def test_parallel_audit_and_lock(self):
        errors = []
        def work(i):
            try:
                core.dispatch("tool_0", {"i": i}, user_id=i, bot_module=self.bot)
            except Exception as exc:
                errors.append(exc)
        threads = [threading.Thread(target=work, args=(i,)) for i in range(24)]
        for t in threads: t.start()
        for t in threads: t.join()
        rows = [json.loads(line) for line in core.AUDIT_PATH.read_text().splitlines()]
        self.assertFalse(errors)
        self.assertEqual(len(rows), 24)
        self.assertTrue(all("args" not in row for row in rows))
    def test_legacy_run_tool_signature(self):
        self.assertEqual(core.run_tool("tool_0", {}, 123, 456, bot_module=self.bot), "ok")
        self.assertEqual(self.bot.called[-1][2:], (None, None))


if __name__ == "__main__":
    unittest.main(verbosity=2)
