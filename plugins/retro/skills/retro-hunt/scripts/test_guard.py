"""The judge reads strangers' listings: it may read its work dir and email its one recipient, nothing else."""
import importlib.util
import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("retro_hunt_run", HERE / "run.py")
run = importlib.util.module_from_spec(spec)
spec.loader.exec_module(run)
PROMPT = (HERE.parent / "references/prompt.md").read_text(encoding="utf-8")
ME = "me@example.com"
WORK = HERE  # any real directory


def guard(tool, args):
    event = json.dumps({"tool_name": tool, "tool_input": args})
    return subprocess.run([sys.executable, "-I", str(HERE / "guard.py"), str(WORK), ME], input=event, text=True,
                          capture_output=True).returncode


def send(**kw):
    return guard("mcp__claude_ai_Gmail__send_message", {"to": [ME], "subject": "s", "body": "b", **kw})


class Guard(unittest.TestCase):
    def test_reads_only_inside_work(self):
        self.assertEqual(0, guard("Read", {"file_path": str(WORK / "candidates.json")}))
        self.assertEqual(0, guard("Read", {"file_path": "photos/x.jpg"}))
        self.assertEqual(2, guard("Read", {"file_path": str(WORK.parent / "SKILL.md")}))
        self.assertEqual(2, guard("Read", {"file_path": str(WORK / ".." / "SKILL.md")}))
        self.assertEqual(2, guard("Glob", {"pattern": "../**"}))
        self.assertEqual(2, guard("Read", {"file_path": "~/.ssh/id_ed25519"}))
        for pattern in ("/etc/**", "D:/data/**", "~/**", "\\\\host\\share\\*"):
            self.assertEqual(2, guard("Glob", {"pattern": pattern}), pattern)
        self.assertEqual(0, guard("Glob", {"pattern": "photos/*.jpg"}))
        self.assertEqual(2, guard("Grep", {"pattern": "x", "path": str(Path.home())}))

    def test_one_recipient_plain_html(self):
        self.assertEqual(0, send(htmlBody='<h2>Top</h2><p><a href="https://www.olx.bg/d/ad/x.html">open</a></p>'))
        self.assertEqual(2, guard("mcp__claude_ai_Gmail__send_message", {"to": ["seller@example.org"], "body": "x"}))
        self.assertEqual(2, send(cc=["seller@example.org"]))
        self.assertEqual(2, send(draftId="d1"))
        self.assertEqual(2, send(htmlBody='<img src="https://x.example/p.gif">'))
        self.assertEqual(2, send(htmlBody='<a href="http://x.example">x</a>'))
        self.assertEqual(2, send(htmlBody='<p style="background:url(https://x.example)">x</p>'))

    def test_everything_else_is_blocked(self):
        for tool, args in (("Bash", {"command": "ls"}), ("PowerShell", {"command": "ls"}),
                           ("Write", {"file_path": str(WORK / "x"), "content": "x"}), ("WebFetch", {"url": "https://x"}),
                           ("mcp__claude_ai_Gmail__create_draft", {"to": [ME]}), ("mcp__claude_ai_Gmail__reply", {})):
            self.assertEqual(2, guard(tool, args), tool)

    def test_garbage_fails_closed(self):
        r = subprocess.run([sys.executable, "-I", str(HERE / "guard.py"), str(WORK), ME], input="not json", text=True,
                           capture_output=True)
        self.assertEqual(2, r.returncode)


class Agreement(unittest.TestCase):
    def test_allowlist_guard_and_prompt_agree(self):
        work = Path("/w")
        cmd, allowed = run.command("m", "/s.json", work)
        self.assertEqual(["Read(//w/**)", "Glob(//w/**)", "Grep(//w/**)", "ToolSearch",
                          "mcp__claude_ai_Gmail__send_message"], allowed)
        self.assertEqual(0, guard("ToolSearch", {"query": "select:mcp__claude_ai_Gmail__send_message"}))
        for banned in ("Bash", "PowerShell", "Write", "Edit", "WebFetch", "WebSearch"):
            self.assertIn(banned, cmd[cmd.index("--disallowedTools"):])
        hook = run.settings_for(work, ME)["hooks"]["PreToolUse"][0]
        self.assertEqual("*", hook["matcher"])
        self.assertTrue(hook["hooks"][0]["command"].endswith(ME))
        self.assertEqual({"{{NOW}}", "{{WORK}}", "{{DIGEST_TO}}", "{{PROFILE}}", "{{WANTS}}", "{{HUNT_NAME}}"},
                         set(re.findall(r"\{\{[A-Z_]+\}\}", PROMPT)))
        self.assertIn("1.95583", PROMPT)
        self.assertEqual("//d/data/x", run.rule_path("D:/data/x"))

    def test_want_lines(self):
        wants = [{"title": "Hyperstone Heist", "cap": 60.0}, {"title": "A", "cap": 20.0}, {"title": "B", "cap": 20.0}]
        self.assertEqual("- Hyperstone Heist: up to 60 €\n- Everything else, up to 20 €: A, B", run.want_lines(wants, 20.0))


if __name__ == "__main__":
    unittest.main()
