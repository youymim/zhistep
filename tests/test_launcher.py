"""Launcher checks without modifying the developer's environment or opening a browser."""
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import Mock, patch

import run
from scripts import setup


class Launch(unittest.TestCase):
    def setUp(self):
        stream = redirect_stdout(StringIO())
        stream.__enter__()
        self.addCleanup(stream.__exit__, None, None, None)

    def test_batch_entrypoint(self):
        data = (setup.ROOT / "启动知阶.bat").read_bytes()
        self.assertNotIn(b"\n", data.replace(b"\r\n", b""))
        lines = data.decode("utf-8").splitlines()
        self.assertIn('pushd "%~dp0" || goto :badfolder', lines)
        self.assertIn('pymanager.exe exec -V:3.12 "scripts\\setup.py" --launch', lines)
        labels = {line[1:] for line in lines if line.startswith(":")}
        for line in lines:
            if "goto :" in line:
                self.assertIn(line.split("goto :")[1], labels)

    def test_existing_environment_left_intact(self):
        with tempfile.TemporaryDirectory() as td, patch.object(setup, "ROOT", Path(td)):
            folder = Path(td) / ".venv"
            folder.mkdir()
            note = folder / "do-not-remove"
            note.write_text("old")
            with patch.object(setup, "compatible", side_effect=[False, True]), patch.object(
                setup.venv, "create"
            ) as create:
                exe = setup.environment(True)
            create.assert_called_once_with(Path(td) / ".venv-zhistep-312", with_pip=True)
            self.assertEqual(exe, Path(td) / ".venv-zhistep-312" / setup.PYTHON)
            self.assertEqual(note.read_text(), "old")

    def test_installed_packages_need_no_index(self):
        with patch.object(setup.subprocess, "run", return_value=Mock(returncode=0)) as proc:
            setup.install("python", True)
            self.assertEqual(proc.call_count, 1)
            self.assertIn("--no-index", proc.call_args.args[0])

    def test_missing_dependencies_trigger_install_and_check(self):
        with patch.object(setup.subprocess, "run", return_value=Mock(returncode=1)) as proc:
            setup.install("python", True)
            self.assertEqual(proc.call_count, 3)
            self.assertNotIn("--no-index", proc.call_args_list[1].args[0])
            self.assertEqual(proc.call_args.args[0][-1], "check")

    def test_duplicate_window(self):
        with patch.object(run, "probe", return_value="ready"), patch.object(
            run, "open_page"
        ) as show, patch.object(run.uvicorn, "run") as server:
            self.assertEqual(run.main(True), 0)
            show.assert_called_once()
            server.assert_not_called()

    def test_other_service(self):
        with patch.object(run, "HTTPConnection") as connection, patch.object(
            run, "open_page"
        ) as show, patch.object(run.uvicorn, "run") as server:
            response = connection.return_value.getresponse.return_value
            response.status = 200
            response.read.return_value = b"<title>Unrelated</title>"
            self.assertEqual(run.main(True), 1)
            show.assert_not_called()
            server.assert_not_called()

    def test_wait_for_page(self):
        with patch.object(run, "probe", side_effect=["absent", "ready"]), patch.object(
            run, "sleep"
        ) as sleep, patch.object(run.webbrowser, "open") as show:
            run.open_when_ready()
            sleep.assert_called_once()
            show.assert_called_once_with("http://127.0.0.1:8765/")
