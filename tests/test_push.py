"""Exercise the pre-push guard without running Git, a browser or a network request."""
import os
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

from scripts import push


class Preflight(unittest.TestCase):
    def setUp(self):
        self.origin = "https://github.com/youymim/zhistep.git"
        self.head, self.remote = "a" * 40, "b" * 40
        self.paths = "classroom/static/app.js\0"
        self.dirty = ""
        self.events = []
        self.enterContext(patch.object(push, "git", side_effect=self.git))
        self.enterContext(patch.object(push, "compatible", return_value=True))
        self.enterContext(patch.object(push, "print", create=True))
        self.run = self.enterContext(patch.object(subprocess, "run", side_effect=self.check))
        self.enterContext(patch.dict(os.environ, AI_PROVIDER="deepseek",
                                     DEEPSEEK_API_KEY="synthetic", ZHISTEP_DB="user.sqlite3"))

    def git(self, *args):
        name = args[0]
        if name == "remote":
            return self.origin
        if name == "branch":
            return "main"
        if name == "rev-parse":
            return self.head
        if name == "status":
            return self.dirty
        if name == "ls-remote":
            return self.remote + "\trefs/heads/main"
        if name == "merge-base":
            return ""
        if name == "diff":
            self.assertIn("--no-renames", args)
            self.assertIn("-z", args)
            self.assertEqual(args[-2:], (self.remote, self.head))
            return self.paths
        if name == "push":
            self.assertEqual(args[1:], ("origin", self.head + ":refs/heads/main"))
            self.events.append("push")
            self.remote = self.head
            return ""
        self.fail(args)

    def check(self, argv, *, cwd, check, env):
        self.assertEqual(Path(argv[0]).parent.parent, push.ROOT / ".venv")
        self.assertEqual(cwd, push.ROOT)
        self.assertTrue(check)
        self.assertNotIn("DEEPSEEK_API_KEY", env)
        self.assertNotEqual(env.get("AI_PROVIDER"), "deepseek")
        self.assertNotEqual(env["ZHISTEP_DB"], "user.sqlite3")
        self.assertEqual(argv[1], "-B")
        self.events.append(" ".join(argv[2:]))

    def test_all_checks_before_push_even_when_last_file_is_documentation(self):
        self.paths = "prompts/turn.txt\0STATUS.md\0"
        push.push()
        self.assertEqual(self.events, ["-m pip check", "check.py", "-m unittest discover -s tests",
                                       "scripts/teaching_check.py", "scripts/browser_check.py",
                                       "scripts/guided_check.py", "scripts/planning_check.py",
                                       "scripts/imports_check.py", "scripts/roadmap_check.py", "push"])

    def test_roadmap_failure_blocks_push(self):
        def fail(argv, **kwargs):
            self.check(argv, **kwargs)
            if argv[-1] == "scripts/roadmap_check.py":
                raise subprocess.CalledProcessError(1, argv)
        self.run.side_effect = fail
        with self.assertRaises(subprocess.CalledProcessError):
            push.push()
        self.assertNotIn("push", self.events)

    def test_docs_only_do_not_require_build_tools(self):
        self.paths = "STATUS.md\0docs/guide.md\0"
        push.push()
        self.assertEqual(self.events, ["push"])

    def test_checking_one_revision_never_pushes_another(self):
        def change(argv, **kwargs):
            self.check(argv, **kwargs)
            self.head = "c" * 40
        self.run.side_effect = change
        with self.assertRaises(SystemExit):
            push.push()
        self.assertNotIn("push", self.events)

    def test_dirty_checkout_and_remote_change_abort(self):
        self.dirty = " M classroom/server.py"
        with self.assertRaises(SystemExit):
            push.push()
        self.dirty = ""

        def advance(argv, **kwargs):
            self.check(argv, **kwargs)
            self.remote = "d" * 40
        self.run.side_effect = advance
        with self.assertRaises(SystemExit):
            push.push()
        self.assertNotIn("push", self.events)
