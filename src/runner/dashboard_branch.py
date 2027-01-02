# -*- coding: utf-8 -*-
"""The encrypted dashboard files, kept on their own one-commit branch.

They are about 10 MB, incompressible and rewritten on every state change; committed to main they
grew the repo to several GB. Here each publish replaces the branch's only commit (force-push), so
old versions are not kept. site/index.html reads the branch directly.

  restore()  once at the start of a run: branch -> dashboard_data/ (git-ignored). Before the
             branch exists, the last copy committed under site/ is used instead.
  publish()  dashboard_data/ -> branch. Refuses if the branch holds something this run has not
             loaded: threads.enc.json is the stored conversation history, not just a view.
"""
import io
import os
import shutil
import subprocess
import tarfile
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BRANCH = "dashboard-data"
DIR_NAME = "dashboard_data"
DATA_DIR = ROOT / DIR_NAME
TIMEOUT = 180  # seconds per network call: a stuck push must not hold up sending


class DashboardBranch:
    def __init__(self, root: Path = ROOT):
        self.root, self.dir = Path(root), Path(root) / DIR_NAME
        self.restored = False
        self.tip = ""        # the branch commit this run has loaded or published ("" = no branch yet)
        self.attempted = ""  # last commit pushed: a push can land and still report a failure

    def _git(self, *args, **kw) -> bytes:
        return subprocess.run(["git", "-C", str(self.root), *args], check=True, stdout=subprocess.PIPE, **kw).stdout

    def _remote_tip(self) -> str:
        out = self._git("ls-remote", "origin", f"refs/heads/{BRANCH}", timeout=TIMEOUT).decode().split()
        return out[0] if out else ""

    def restore(self) -> None:
        tip = self._remote_tip()
        shutil.rmtree(self.dir, ignore_errors=True)
        self.dir.mkdir()
        if tip:
            self._git("fetch", "-q", "origin", tip, timeout=TIMEOUT)
            with tarfile.open(fileobj=io.BytesIO(self._git("archive", tip))) as tar:
                tar.extractall(self.dir, filter="data")
        else:
            site = self.root / "site"
            for f in [*site.glob("*.enc.json"), *site.glob("att/*.json")]:
                target = self.dir / f.relative_to(site)
                target.parent.mkdir(exist_ok=True)
                shutil.copyfile(f, target)
        self.tip, self.restored = tip, True

    def publish(self) -> None:
        if not self.restored:
            raise RuntimeError("dashboard files were not restored: not publishing over the branch")
        remote = self._remote_tip()
        if remote not in (self.tip, self.attempted):
            raise RuntimeError(f"{BRANCH} changed outside this run: not overwriting it")
        git_dir = self._git("rev-parse", "--absolute-git-dir").decode().strip()
        with tempfile.TemporaryDirectory() as tmp:  # a throwaway index: main's index is never touched
            env = {**os.environ, "GIT_DIR": git_dir, "GIT_WORK_TREE": str(self.dir.resolve()),
                   "GIT_INDEX_FILE": str(Path(tmp) / "index")}
            subprocess.run(["git", "add", "-A", "-f", "."], check=True, cwd=self.dir, env=env)
            tree = subprocess.run(["git", "write-tree"], check=True, cwd=self.dir, env=env,
                                  stdout=subprocess.PIPE).stdout.decode().strip()
        commit = self._git("commit-tree", tree, "-m", "dashboard data").decode().strip()  # no parent
        self.tip, self.attempted = remote, commit
        self._git("push", "-q", f"--force-with-lease=refs/heads/{BRANCH}:{remote}", "origin",
                  f"{commit}:refs/heads/{BRANCH}", timeout=TIMEOUT)
        self.tip = commit
