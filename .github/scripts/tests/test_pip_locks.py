"""Offline checks for SHA256-pinned pip lockfiles and pinned workflow/Dockerfile package installs."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pip_locks

ROOT = Path(__file__).resolve().parents[3]


class PipLocksTests(unittest.TestCase):
    def test_repository_lockfiles_and_workflows_are_hash_pinned(self):
        self.assertEqual(pip_locks.check_repo(ROOT), [])

    def test_parse_lockfile_rejects_missing_or_invalid_hashes(self):
        with self.assertRaisesRegex(ValueError, "missing --hash"):
            pip_locks.parse_lockfile("ruff==0.17.6\n", "test.lock")
        with self.assertRaisesRegex(ValueError, "invalid sha256 digest"):
            pip_locks.parse_lockfile("ruff==0.17.6 --hash=sha256:not-a-hash\n", "test.lock")
        with self.assertRaisesRegex(ValueError, "duplicate sha256"):
            digest = "a" * 64
            pip_locks.parse_lockfile(f"ruff==0.17.6 --hash=sha256:{digest} --hash=sha256:{digest}\n", "test.lock")

    def test_refresh_hashes_preserves_platform_marker(self):
        spec = pip_locks.LockSpec(path="test.lock")
        pin = 'pywin32==312 ; sys_platform == "win32"'
        old_hash, new_hash = "a" * 64, "b" * 64
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            lock = root / spec.path
            lock.write_text(f"{pin} --hash=sha256:{old_hash}\n", encoding="utf-8")
            with (
                patch.object(pip_locks, "LOCK_SPECS", (spec,)),
                patch.object(pip_locks, "fetch_pypi_hashes", return_value=(new_hash,)) as fetch,
            ):
                pip_locks.refresh_hashes(root)
                self.assertEqual(pip_locks.check_repo(root), [])

            fetch.assert_called_once_with("pywin32", "312")
            refreshed = lock.read_text(encoding="utf-8")
            self.assertIn(f"{pin} \\\n    --hash=sha256:{new_hash}\n", refreshed)

    def test_check_repo_rejects_platform_markers_on_required_pins(self):
        spec = pip_locks.LockSpec(path="test.lock", direct=("ruff==0.17.6",))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pin = 'ruff==0.17.6 ; sys_platform == "win32"'
            (root / spec.path).write_text(f"{pin} --hash=sha256:{'a' * 64}\n", encoding="utf-8")
            with patch.object(pip_locks, "LOCK_SPECS", (spec,)):
                self.assertEqual(
                    pip_locks.check_repo(root),
                    ["test.lock: required package ruff from test.lock must not have a platform marker"],
                )

    def test_check_repo_detects_source_version_drift(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".github" / "workflows").mkdir(parents=True)
            for spec in pip_locks.LOCK_SPECS:
                src = ROOT / spec.path
                dest = root / spec.path
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
                for source in spec.sources:
                    source_dest = root / source
                    source_dest.parent.mkdir(parents=True, exist_ok=True)
                    source_dest.write_text((ROOT / source).read_text(encoding="utf-8"), encoding="utf-8")

            self.assertEqual(pip_locks.check_repo(root), [])

            (root / ".github" / "requirements-validation.txt").write_text("ruff==9.9.9\n", encoding="utf-8")
            errors = pip_locks.check_repo(root)
            self.assertEqual(len(errors), 1)
            self.assertIn("version mismatch for ruff", errors[0])

    def test_find_unpinned_commands_flags_pip_and_npm_and_allows_pinned(self):
        workflow = """
jobs:
  test:
    steps:
      - name: Pinned pip
        run: python -m pip install --require-hashes -c req.txt -r req.lock
      - name: Unpinned pip
        run: python -m pip install -r req.txt
      - name: Unpinned pip in docker bash -c
        run: |
          docker run --rm python:3.12-slim bash -c 'pip install --quiet -r evaluations/requirements.txt'
      - name: Pinned pip in docker bash -c
        run: |
          docker run --rm python:3.12-slim bash -c 'pip install --quiet --require-hashes -c evaluations/requirements.txt -r evaluations/requirements.lock'
      - name: Pinned npm ci
        run: npm --prefix workbench/frontend ci
      - name: Unpinned npm exec install
        run: npm --prefix workbench/frontend exec -- playwright install chromium
      - name: Local playwright binary
        run: ./workbench/frontend/node_modules/.bin/playwright install --with-deps chromium
"""
        findings = pip_locks.find_unpinned_commands(workflow, is_dockerfile=False)
        messages = [message for _, message in findings]
        self.assertEqual(len(messages), 3)
        self.assertTrue(any("unpinned pip install: python -m pip install -r req.txt" in msg for msg in messages))
        self.assertTrue(any("unpinned pip install: pip install --quiet -r evaluations/requirements.txt" in msg for msg in messages))
        self.assertTrue(any("unpinned npm command: npm --prefix workbench/frontend exec -- playwright install chromium" in msg for msg in messages))

    def test_find_unpinned_commands_checks_dockerfiles(self):
        dockerfile = """
FROM python:3.14-slim-bookworm
RUN pip install --no-cache-dir --require-hashes -c requirements.txt -r requirements.lock
RUN pip install --no-cache-dir -r requirements.txt
"""
        findings = pip_locks.find_unpinned_commands(dockerfile, is_dockerfile=True)
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0][0], 4)
        self.assertIn("unpinned pip install", findings[0][1])

    def test_workbench_dockerignore_allows_lockfile(self):
        rules = (ROOT / "workbench" / ".dockerignore").read_text(encoding="utf-8").splitlines()
        self.assertIn("!requirements.lock", [line.strip() for line in rules])


if __name__ == "__main__":
    unittest.main()
