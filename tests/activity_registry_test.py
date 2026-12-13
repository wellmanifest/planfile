from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "activity_registry.py"
POLICY = ROOT / "profiles" / "workspace-activity.policy"
NOW = datetime(2026, 12, 13, 12, tzinfo=timezone.utc)


def find_policy_checker() -> Path | None:
    current = ROOT
    for _ in range(4):
        candidate = current / "policy-dsl" / "tests" / "policy_dsl_check.py"
        if candidate.is_file() and not candidate.is_symlink():
            return candidate
        current = current.parent
    return None


CHECKER = find_policy_checker()


def git(repo: Path, *args: str, env: dict[str, str] | None = None) -> None:
    result = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        env={**os.environ, **(env or {})},
    )
    if result.returncode != 0:
        raise AssertionError(result.stderr or result.stdout)


def make_repo(
    workspace: Path,
    name: str,
    *,
    author: str,
    email: str,
    epoch: int,
    dirty: bool = False,
    lease: bool = False,
    planfile: bool = False,
) -> Path:
    repo = workspace / name
    repo.mkdir()
    git(repo, "init", "-q")
    git(repo, "remote", "add", "origin", f"git@github.com:wellmanifest/{name}.git")
    env = {
        "GIT_AUTHOR_NAME": author,
        "GIT_AUTHOR_EMAIL": email,
        "GIT_COMMITTER_NAME": author,
        "GIT_COMMITTER_EMAIL": email,
        "GIT_AUTHOR_DATE": f"@{epoch} +0000",
        "GIT_COMMITTER_DATE": f"@{epoch} +0000",
    }
    if planfile:
        config = repo / ".planfile"
        config.mkdir()
        (config / "config.yaml").write_text(
            "prefix: TST\nproject: test\nnext_id: 3\n", encoding="utf-8"
        )
        workflow = repo / ".github" / "workflows"
        workflow.mkdir(parents=True)
        (workflow / "planfile-github-sync.yml").write_text("name: sync\n", encoding="utf-8")
        git(repo, "add", "-A")
    git(repo, "commit", "-q", "--allow-empty", "-m", f"work by {author}", env=env)
    if dirty:
        (repo / "dirty.txt").write_text("active\n", encoding="utf-8")
    if lease:
        leases = repo / ".subactor" / "leases"
        leases.mkdir(parents=True)
        (leases / "ticket-001.json").write_text(json.dumps({
            "phase": "editing",
            "expiresAt": "2026-12-13T13:00:00Z",
        }), encoding="utf-8")
    return repo


@unittest.skipUnless(CHECKER, "sibling wellmanifest/policy-dsl checker is required")
class ActivityRegistryTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="activity-registry-")
        self.workspace = Path(self.temp.name)
        now_epoch = int(NOW.timestamp())
        make_repo(self.workspace, "current-repo", author="Alice", email="alice@example.com",
                  epoch=now_epoch - 30 * 86400, dirty=True)
        make_repo(self.workspace, "recent-repo", author="Alice", email="alice@example.com",
                  epoch=now_epoch - 2 * 86400, planfile=True)
        make_repo(self.workspace, "old-repo", author="Alice", email="alice@example.com",
                  epoch=now_epoch - 30 * 86400)
        make_repo(self.workspace, "other-repo", author="Bob", email="bob@example.com",
                  epoch=now_epoch - 1 * 86400)
        make_repo(self.workspace, "lease-repo", author="Bob", email="bob@example.com",
                  epoch=now_epoch - 40 * 86400, lease=True)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def run_registry(self, *args: str, policy: Path = POLICY) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                sys.executable, str(SCRIPT), str(self.workspace),
                "--user", "alice@example.com",
                "--policy", str(policy),
                "--policy-dsl-check", str(CHECKER),
                "--now", "2026-12-13T12:00:00Z",
                *args,
            ],
            capture_output=True,
            text=True,
            timeout=60,
        )

    def selected(self, result: subprocess.CompletedProcess[str]) -> dict[str, dict]:
        self.assertEqual(0, result.returncode, result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual("wellmanifest.planfile/activity-registry/v1", payload["schema"])
        return {row["name"]: row for row in payload["repos"]}

    def test_current_selects_dirty_and_live_lease(self) -> None:
        rows = self.selected(self.run_registry("--mode", "current"))
        self.assertEqual({"current-repo", "lease-repo"}, set(rows))

    def test_recent_selects_active_and_recent_work(self) -> None:
        rows = self.selected(self.run_registry("--mode", "recent", "--recent-days", "7"))
        self.assertEqual({"current-repo", "lease-repo", "recent-repo"}, set(rows))
        self.assertEqual(["INCLUDE_RECENT"], rows["recent-repo"]["included_by"])
        self.assertEqual("wellmanifest/recent-repo", rows["recent-repo"]["repository"])
        self.assertEqual(
            {"implemented": True, "ci_sync": True, "prefix": "TST", "project": "test", "next_id": "3"},
            rows["recent-repo"]["planfile"],
        )

    def test_all_selects_any_user_activity(self) -> None:
        rows = self.selected(self.run_registry("--mode", "all"))
        self.assertEqual({"current-repo", "lease-repo", "old-repo", "recent-repo"}, set(rows))
        self.assertNotIn("other-repo", rows)

    def test_onedev_projection_groups_by_owner(self) -> None:
        result = self.run_registry("--mode", "all", "--format", "onedev")
        self.assertEqual(0, result.returncode, result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual("onedev.pr-account-inventory/v1", payload["schema"])
        self.assertEqual(
            ["wellmanifest/current-repo", "wellmanifest/lease-repo",
             "wellmanifest/old-repo", "wellmanifest/recent-repo"],
            payload["accounts"]["wellmanifest"],
        )

    def test_unknown_policy_action_fails_closed(self) -> None:
        policy = self.workspace / "invalid.policy"
        policy.write_text(
            "DOCUMENT WORKSPACE_ACTIVITY_REGISTRY\nVERSION 1\nMODE PROCEDURAL\n"
            "RULE INCLUDE_CURRENT\nWHEN CURRENT_ACTIVITY = TRUE\nDO EXPLODE\n",
            encoding="utf-8",
        )
        result = self.run_registry("--mode", "current", policy=policy)
        self.assertEqual(2, result.returncode)
        self.assertIn("unsupported action", result.stderr)

    def test_unknown_policy_symbol_fails_closed(self) -> None:
        policy = self.workspace / "unknown-symbol.policy"
        policy.write_text(
            "DOCUMENT WORKSPACE_ACTIVITY_REGISTRY\nVERSION 1\nMODE PROCEDURAL\n"
            "RULE INCLUDE_CURRENT\nWHEN UNKNOWN_FACT = TRUE\nDO INCLUDE_REPOSITORY\n",
            encoding="utf-8",
        )
        result = self.run_registry("--mode", "current", policy=policy)
        self.assertEqual(2, result.returncode)
        self.assertIn("unresolved policy symbol", result.stderr)


if __name__ == "__main__":
    unittest.main()
