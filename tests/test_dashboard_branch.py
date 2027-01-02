# -*- coding: utf-8 -*-
"""The dashboard files live on a one-commit branch, so the repo stops growing with every update.
Real git repos in a temp dir, no network.

Run from the repo root:  .venv/bin/python -m unittest discover -s tests -v
"""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from runner import tick  # noqa: E402
from runner.dashboard_branch import BRANCH, DashboardBranch  # noqa: E402
from test_resilience import GIT_ENV, git  # noqa: E402
from test_runner import make_state  # noqa: E402


class DashboardBranchTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.remote = self.tmp / "remote.git"
        git(self.tmp, "init", "-q", "--bare", "-b", "main", str(self.remote))
        self.repo = self.tmp / "run1"
        git(self.tmp, "init", "-q", "-b", "main", str(self.repo))
        git(self.repo, "remote", "add", "origin", str(self.remote))
        self.st, self.key = make_state(self.repo, n=2)
        (self.repo / ".gitignore").write_text("dashboard_data/\n")
        (self.repo / "site" / "att").mkdir(parents=True)
        (self.repo / "site" / "index.html").write_text("page")
        (self.repo / "site" / "threads.enc.json").write_text("old threads")
        (self.repo / "site" / "att" / "a.json").write_text("file a")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "init")
        git(self.repo, "push", "-q", "-u", "origin", "main")
        env = mock.patch.dict(os.environ, GIT_ENV)
        env.start()
        self.addCleanup(env.stop)

    def clone(self, name):
        git(self.tmp, "clone", "-q", str(self.remote), str(self.tmp / name))
        return self.tmp / name

    def remote_files(self):
        return git(self.remote, "ls-tree", "-r", "--name-only", BRANCH).split()

    def started(self, repo):
        d = DashboardBranch(repo)
        d.restore()
        return d

    def test_first_run_seeds_from_site_without_the_page(self):
        d = self.started(self.repo)
        d.publish()
        self.assertEqual(self.remote_files(), ["att/a.json", "threads.enc.json"])

    def test_many_updates_stay_one_commit_and_leave_main_alone(self):
        d, main = self.started(self.repo), git(self.remote, "rev-parse", "main")
        for i in range(4):
            (d.dir / "data.enc.json").write_text(f"version {i}")
            d.publish()
        self.assertEqual(git(self.remote, "rev-list", "--count", BRANCH).strip(), "1")
        self.assertEqual(git(self.remote, "show", f"{BRANCH}:data.enc.json"), "version 3")
        self.assertEqual(git(self.remote, "rev-parse", "main"), main)
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")

    def test_next_run_restores_the_latest_history_not_the_old_site_copy(self):
        d = self.started(self.repo)
        (d.dir / "threads.enc.json").write_text("new threads")
        d.publish()
        nxt = self.started(self.clone("run2"))
        self.assertEqual((nxt.dir / "threads.enc.json").read_text(), "new threads")
        self.assertEqual((nxt.dir / "att" / "a.json").read_text(), "file a")
        nxt.publish()  # and it can carry on publishing
        self.assertEqual(git(self.remote, "show", f"{BRANCH}:threads.enc.json"), "new threads")

    def test_refuses_to_overwrite_history_it_never_loaded(self):
        stale = self.started(self.repo)
        other = self.started(self.clone("other"))
        (other.dir / "threads.enc.json").write_text("newer threads")
        other.publish()
        git(self.repo, "fetch", "-q", "origin")  # git_refresh does this every minute
        with self.assertRaises(RuntimeError):
            stale.publish()
        self.assertEqual(git(self.remote, "show", f"{BRANCH}:threads.enc.json"), "newer threads")

    def test_publish_before_restore_is_refused(self):
        with self.assertRaises(RuntimeError):
            DashboardBranch(self.repo).publish()

    def test_recovers_when_a_push_landed_but_reported_failure(self):
        d, real = self.started(self.repo), subprocess.run

        def lands_then_times_out(cmd, *a, **k):
            out = real(cmd, *a, **k)
            if "push" in cmd:
                raise subprocess.TimeoutExpired(cmd, 1)
            return out
        with mock.patch("runner.dashboard_branch.subprocess.run", lands_then_times_out):
            with self.assertRaises(subprocess.TimeoutExpired):
                d.publish()
        (d.dir / "data.enc.json").write_text("after")
        d.publish()
        self.assertEqual(git(self.remote, "show", f"{BRANCH}:data.enc.json"), "after")

    def test_state_checkpoint_never_commits_dashboard_files(self):
        d = self.started(self.repo)
        (d.dir / "data.enc.json").write_text("x")
        self.st.by_id("P0001")["status"] = "sent"
        old = os.getcwd()
        os.chdir(self.repo)
        try:
            tick.git_checkpoint(self.st, self.key, tick.Config({"GIT_PUSH": "1"}))
        finally:
            os.chdir(old)
        changed = git(self.remote, "show", "--name-only", "--format=", "main").split()
        self.assertTrue(changed and all(f.startswith("state/") for f in changed), changed)


if __name__ == "__main__":
    unittest.main()
