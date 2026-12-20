"""Offline CLI-flow tests. The fake executable never contacts AWS."""

import os
from pathlib import Path
import subprocess
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().with_name("manage.sh")
FAKE_AWS = """#!/bin/bash
set -eu
[[ "$1 $2 $3 $4 $5" == "--profile ledgerworks --region us-east-2 --no-cli-pager" ]]
shift 5
echo "$*" >> "$AWS_TEST_LOG"
case "$1 $2" in
  "sts get-caller-identity") echo '{}' ;;
  "cloudformation describe-stacks")
    case "$*" in
      *StackStatus*Outputs*) echo '{"Status":"CREATE_COMPLETE"}' ;;
      *OutputKey*InstanceId*) echo i-test ;;
      *OutputKey*DatabaseId*) echo test-db ;;
      *OutputKey*BucketName*) echo ledgerworks-demo-documentbucket-test ;;
      *)
        if [[ "${AWS_TEST_MODE:-}" == denied ]]; then
          echo "AccessDenied" >&2; exit 254
        elif [[ -f "$AWS_TEST_STATE" ]]; then
          echo CREATE_COMPLETE
        else
          echo "Stack with id ledgerworks-demo does not exist" >&2; exit 254
        fi ;;
    esac ;;
  "ec2 describe-instance-types")
    if [[ "${AWS_TEST_MODE:-}" == ineligible ]]; then echo False; else echo True; fi ;;
  "ssm get-parameter") echo ami-test ;;
  "ec2 describe-images") echo True ;;
  "rds describe-orderable-db-instance-options")
    if [[ "$*" == *AvailabilityZones* ]]; then
      printf 'us-east-2a\\tus-east-2b\\n'
    else printf '17.2\\t17.10\\t17.3\\n'; fi ;;
  "ec2 describe-instance-type-offerings") echo us-east-2a ;;
  "cloudformation validate-template") echo '{}' ;;
  "cloudformation deploy") touch "$AWS_TEST_STATE" ;;
  "ec2 describe-instances"|"s3api get-public-access-block") echo True ;;
  "rds describe-db-instances")
    if [[ "${AWS_TEST_MODE:-}" == insecure && "$*" == *'==`false`'* ]]; then
      echo False
    else echo True; fi ;;
  "ssm describe-instance-information") echo Online ;;
  "cloudformation list-stack-resources")
    if [[ "${AWS_TEST_MODE:-}" == wrong-bucket ]]; then
      echo another-project-bucket
    else echo ledgerworks-demo-documentbucket-test; fi ;;
  "s3api get-bucket-versioning") echo None ;;
  "s3 rm") echo removed ;;
  "cloudformation delete-stack") rm -f "$AWS_TEST_STATE" ;;
  "cloudformation wait") echo complete ;;
  *) echo "Unexpected mocked command: $*" >&2; exit 99 ;;
esac
"""


class ManageTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        root = Path(self.directory.name)
        fake = root / "aws"
        fake.write_text(FAKE_AWS)
        fake.chmod(0o700)
        self.log = root / "calls"
        self.state = root / "state"
        self.env = {
            **os.environ,
            "PATH": f"{root}:{os.environ['PATH']}",
            "AWS_TEST_LOG": str(self.log),
            "AWS_TEST_STATE": str(self.state),
        }

    def run_manage(self, command, response="", mode=""):
        return subprocess.run(
            ["bash", str(SCRIPT), command],
            input=response,
            text=True,
            capture_output=True,
            env={**self.env, "AWS_TEST_MODE": mode},
            timeout=15,
        )

    def test_create_and_retry(self):
        result = self.run_manage("create", "FREE\n")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Infrastructure verification passed", result.stdout)
        self.assertIn("PostgresVersion=17.10", self.log.read_text())
        result = self.run_manage("create")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.log.read_text().count("cloudformation deploy"), 1)

    def test_cancel(self):
        result = self.run_manage("create", "NO\n")
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("cloudformation deploy", self.log.read_text())

    def test_access_denied(self):
        self.assertNotEqual(self.run_manage("create", "FREE\n", "denied").returncode, 0)
        self.assertNotIn("cloudformation deploy", self.log.read_text())

    def test_ineligible(self):
        self.assertNotEqual(self.run_manage("create", "FREE\n", "ineligible").returncode, 0)
        self.assertNotIn("cloudformation deploy", self.log.read_text())

    def test_insecure_database(self):
        self.state.touch()
        result = self.run_manage("status", mode="insecure")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("RDS readiness or security check failed", result.stderr)

    def test_delete_requires_confirmation(self):
        self.state.touch()
        self.assertNotEqual(self.run_manage("delete", "NO\n").returncode, 0)
        self.assertNotIn("s3 rm", self.log.read_text())
        self.assertNotIn("cloudformation delete-stack", self.log.read_text())

    def test_delete_specific_bucket(self):
        self.state.touch()
        result = self.run_manage("delete", "DELETE ledgerworks-demo\n")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("s3 rm s3://ledgerworks-demo-documentbucket-test/", self.log.read_text())
        self.assertIn("cloudformation delete-stack", self.log.read_text())

    def test_unexpected_bucket_refused(self):
        self.state.touch()
        result = self.run_manage("delete", "DELETE ledgerworks-demo\n", "wrong-bucket")
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("s3 rm", self.log.read_text())
        self.assertNotIn("cloudformation delete-stack", self.log.read_text())


if __name__ == "__main__":
    unittest.main()
