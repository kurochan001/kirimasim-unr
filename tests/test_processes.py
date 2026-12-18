"""Child processes and the output directory: nothing is left running, nothing but plain files is published."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from support import PLAN, REPO, AnalyzeCase

from kirimasim_unr import procs, report
from kirimasim_unr.errors import UnrError

# A leader whose child ignores SIGTERM. The child's command line carries the test's directory.
LEADER = """\
import os, subprocess, sys, time
subprocess.Popen([sys.executable, "-c",
                  "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); "
                  "open('ready', 'w').close(); time.sleep(60)", os.getcwd()])
while not os.path.exists("ready"):
    time.sleep(0.01)
time.sleep(float(sys.argv[1]))
"""


def assert_gone(test: unittest.TestCase, needle: str) -> None:
    """No live process has ``needle`` in its command line (a killed orphan may stay as a zombie)."""
    deadline = time.monotonic() + 5
    while True:
        listing = subprocess.run(["ps", "-A", "-ww", "-o", "stat=", "-o", "args="],
                                 capture_output=True, text=True, check=True).stdout
        left = [line for line in listing.splitlines() if needle in line and not line.lstrip().startswith("Z")]
        if not left:
            return
        if time.monotonic() > deadline:
            test.fail(f"子プロセスが残っています: {left}")
        time.sleep(0.05)


class Group(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory(prefix="unr-test-")
        self.addCleanup(temporary.cleanup)
        self.work = Path(temporary.name)

    def run_leader(self, seconds: str, timeout_s: float) -> procs.Execution:
        (self.work / "leader.py").write_text(LEADER, encoding="utf-8")
        execution = procs.run([sys.executable, "leader.py", seconds], self.work, timeout_s,
                              self.work / "out.txt", self.work / "err.txt")
        self.assertTrue((self.work / "ready").exists(), (self.work / "err.txt").read_text(encoding="utf-8"))
        return execution

    def test_child_that_ignores_sigterm(self) -> None:
        # The leader obeys SIGTERM at once; its child does not, and must not outlive the time limit.
        execution = self.run_leader("60", 2.0)
        self.assertTrue(execution.timed_out)
        self.assertIsNone(execution.returncode)
        assert_gone(self, os.path.realpath(self.work))

    def test_child_left_by_a_normal_exit(self) -> None:
        execution = self.run_leader("0", 30.0)
        self.assertFalse(execution.timed_out)
        self.assertEqual(execution.returncode, 0)
        assert_gone(self, os.path.realpath(self.work))

    def test_file_that_cannot_start(self) -> None:
        path = self.work / "tool"
        path.write_text("not a program\n", encoding="utf-8")
        path.chmod(0o755)
        with self.assertRaises(UnrError) as caught:
            procs.run([str(path)], self.work, 5, self.work / "out.txt", self.work / "err.txt")
        self.assertEqual(caught.exception.exit_code, 3)
        self.assertIn("起動できません", caught.exception.message)


class Terminated(AnalyzeCase):
    def test_sigterm_stops_the_checker(self) -> None:
        # `timeout` or a cancelled CI job signals UNR alone: the checker runs in a group of its own.
        self.set_formal(depth=3, timeout_s=60)
        self.fork_scenario(sleep=50)
        environment = dict(os.environ, PYTHONPATH=str(REPO), PYTHONIOENCODING="utf-8",
                           PYTHONDONTWRITEBYTECODE="1", **self.extra_env)
        process = subprocess.Popen([sys.executable, "-m", "kirimasim_unr", "analyze", PLAN, "--out", "out/analyze"],
                                   cwd=self.tree.root, env=environment, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.PIPE, text=True, encoding="utf-8")
        deadline = time.monotonic() + 60
        while not self.launches(self.fork_log) and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertTrue(self.launches(self.fork_log), "偽のフォークが起動していません")
        process.send_signal(signal.SIGTERM)
        _, stderr = process.communicate(timeout=30)
        self.assertEqual(process.returncode, 130, stderr)
        self.assertIn("中断しました", stderr)
        self.assertFalse((self.out() / "manifest.json").exists())
        assert_gone(self, str(self.bin / "kirimasim-formal"))


class Published(unittest.TestCase):
    def test_special_files_are_refused(self) -> None:
        with tempfile.TemporaryDirectory(prefix="unr-test-") as base:
            for name, make in (("pipe", os.mkfifo), ("link", lambda p: os.symlink("elsewhere", p))):
                with self.subTest(name):
                    out = report.OutputDirectory(os.path.join(base, f"out-{name}"))
                    out.create()
                    (out.path / "evidence").mkdir()
                    make(out.path / "evidence" / name)
                    with self.assertRaises(OSError) as caught:
                        report.publish(out, report.Documents({}, {}, {}), {})
                    self.assertIn(f"evidence/{name}", str(caught.exception))
                    self.assertFalse((out.path / "manifest.json").exists())


if __name__ == "__main__":
    unittest.main()
