"""Offline tests for deployment authorization inputs and guarded rollback."""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cd


SHA = "a" * 40
DIGEST = "b" * 64


class DeploymentTests(unittest.TestCase):
    def test_deploy_parameters(self):
        self.assertEqual(cd.release_parameters("deploy", SHA, DIGEST),
                         {"Operation": ["deploy"], "ReleaseSha": [SHA],
                          "ArchiveDigest": [DIGEST]})

    def test_reject_invalid_deploy_parameters(self):
        for sha, digest in [("../release", DIGEST), (SHA, "bad"), ("A" * 40, DIGEST)]:
            with self.subTest(sha=sha, digest=digest), self.assertRaises(ValueError):
                cd.release_parameters("deploy", sha, digest)

    def test_rollback_cannot_choose_arbitrary_release(self):
        self.assertEqual(cd.release_parameters("rollback"), {"Operation": ["rollback"]})
        with self.assertRaises(ValueError):
            cd.release_parameters("rollback", SHA, DIGEST)

    def test_require_specific_release_and_real_queue(self):
        log = f"REAL QUEUE SMOKE PASSED\nHOST DEPLOYMENT PASSED: {SHA}"
        cd.require_marker("deploy", log, SHA)
        for bad in (log.replace(SHA, "c" * 40), log.splitlines()[1]):
            with self.assertRaises(RuntimeError):
                cd.require_marker("deploy", bad, SHA)
        cd.require_marker("rollback", f"ROLLBACK PASSED: {SHA}")

    @patch("cd.aws")
    def test_incomplete_stack_refused(self, aws):
        aws.return_value = json.dumps({"Stacks": [{"StackStatus": "UPDATE_IN_PROGRESS"}]})
        with self.assertRaises(RuntimeError):
            cd.outputs()

    @patch("cd.aws")
    def test_ssm_success_only_on_restricted_document(self, aws):
        aws.side_effect = ["command-1", json.dumps({"Status": "Success",
            "StandardOutputContent": "ok"})]
        config = {"InstanceId": "i-example", "ReleaseDocumentName": "release-doc"}
        self.assertEqual(cd.execute(config, cd.release_parameters("rollback")), "ok")
        args = aws.call_args_list[0].args
        self.assertIn("release-doc", args)
        self.assertNotIn("AWS-RunShellScript", args)
        self.assertNotIn("secretsmanager", args)

    @patch("cd.aws")
    def test_ssm_failure_is_failure(self, aws):
        aws.side_effect = ["command-1", json.dumps({"Status": "Failed",
            "StandardOutputContent": "failed"})]
        with self.assertRaises(RuntimeError):
            cd.execute({"InstanceId": "i-example", "ReleaseDocumentName": "release-doc"},
                       cd.release_parameters("deploy", SHA, DIGEST))

    @patch("cd.outputs")
    def test_reject_non_main_before_aws(self, outputs):
        with patch.dict(os.environ, {"GITHUB_REF": "refs/heads/feature"}), patch(
            "sys.argv", ["cd.py", "deploy"]
        ), self.assertRaises(SystemExit):
            cd.main()
        outputs.assert_not_called()


class RollbackTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.release = self.root / "releases" / SHA
        self.current = self.root / "releases" / ("c" * 40)
        self.release.mkdir(parents=True)
        self.current.mkdir()
        (self.root / "previous").symlink_to(self.release)
        (self.root / "current").symlink_to(self.current)
        controller = Path(__file__).with_name("release-control.sh").read_text()
        self.script = self.root / "controller.sh"
        self.script.write_text(controller.replace("ROOT=/opt/ledgerworks",
                                                 f"ROOT={self.root}"))
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        for name, script in {
            "docker": """#!/bin/bash
echo "$*" >> "$TEST_LOG"
if [[ "$*" == *"run --rm"* && "${REJECT_SCHEMA:-0}" == 1 ]]; then exit 1; fi
if [[ "$1" == image && "${MISSING_IMAGES:-0}" == 1 ]]; then exit 1; fi
exit 0
""",
            "curl": '#!/bin/bash\necho ready\n',
        }.items():
            target = bin_dir / name
            target.write_text(script)
            target.chmod(0o755)
        self.env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}",
                    "TEST_LOG": str(self.root / "calls")}

    def run_rollback(self, **flags):
        return subprocess.run(["bash", str(self.script), "rollback"],
                              env={**self.env, **flags}, capture_output=True, text=True)

    def test_rollback_switches_successful_release(self):
        result = self.run_rollback()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual((self.root / "current").resolve(), self.release)
        self.assertEqual((self.root / "previous").resolve(), self.current)
        self.assertIn(f"ROLLBACK PASSED: {SHA}", result.stdout)
        self.assertIn("--no-build", (self.root / "calls").read_text())

    def test_schema_mismatch_leaves_running_release_unchanged(self):
        result = self.run_rollback(REJECT_SCHEMA="1")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("schema check failed", result.stdout)
        self.assertEqual((self.root / "current").resolve(), self.current)
        self.assertNotIn(" up -d ", (self.root / "calls").read_text())

    def test_missing_images_leave_running_release_unchanged(self):
        result = self.run_rollback(MISSING_IMAGES="1")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual((self.root / "current").resolve(), self.current)
        self.assertNotIn("run --rm", (self.root / "calls").read_text())

    def test_missing_release_refused_before_docker(self):
        self.release.rmdir()
        result = self.run_rollback()
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.root / "calls").exists())


if __name__ == "__main__":
    unittest.main()
