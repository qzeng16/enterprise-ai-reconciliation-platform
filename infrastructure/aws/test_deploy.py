"""Offline deployment tests. No AWS calls, no cloud resources created."""
import importlib.util
import json
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock

spec = importlib.util.spec_from_file_location(
    "deploy", Path(__file__).resolve().with_name("deploy.py")
)
deploy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(deploy)

OUTPUTS = {
    "BucketName": "ledgerworks-demo-documentbucket-example",
    "DatabaseHost": "example.us-east-2.rds.amazonaws.com",
    "ApplicationSecretArn": "arn:aws:secretsmanager:us-east-2:123456789012:secret:app",
    "DatabaseSecretArn": "arn:aws:secretsmanager:us-east-2:123456789012:secret:master",
    "InstanceId": "i-123",
    "PublicIp": "192.0.2.10",
}
SHA = "a" * 40
DIGEST = "b" * 64


class DeployTests(unittest.TestCase):
    def test_remote_shell_and_secret_isolation(self):
        script = "\n".join(deploy.remote_commands(OUTPUTS, SHA, f"releases/{SHA}.tar.gz", DIGEST))
        result = subprocess.run(["bash", "-n"], input=script, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn(OUTPUTS["DatabaseSecretArn"], script)
        self.assertIn(OUTPUTS["ApplicationSecretArn"], script)
        self.assertIn(DIGEST, script)
        self.assertIn("sha256sum -c", script)
        self.assertIn("flock -n", script)

    @patch.object(deploy, "run")
    def test_reject_dirty_tree(self, run):
        run.return_value.stdout = " M backend/app/main.py\n"
        with self.assertRaises(SystemExit):
            deploy.release_sha()

    @patch.object(deploy, "run")
    def test_reject_tracked_secret(self, run):
        run.side_effect = [
            MagicMock(stdout=""),
            MagicMock(stdout=SHA),
            MagicMock(stdout="backend/.env.production\n"),
        ]
        with self.assertRaises(SystemExit):
            deploy.release_sha()

    @patch.object(deploy, "run")
    def test_accept_clean_commit(self, run):
        paths = [
            "backend/requirements.txt", "backend/Dockerfile",
            "frontend/package-lock.json", "frontend/Dockerfile",
            "infrastructure/aws/host-deploy.sh", "infrastructure/aws/compose.aws.yaml",
        ]
        run.side_effect = [MagicMock(stdout=""), MagicMock(stdout=SHA), MagicMock(stdout="\n".join(paths))]
        self.assertEqual(deploy.release_sha(), SHA)

    @patch.object(deploy, "aws")
    def test_reject_incomplete_stack(self, aws):
        aws.return_value = json.dumps({"Stacks": [{"StackStatus": "UPDATE_IN_PROGRESS"}]})
        with self.assertRaises(SystemExit):
            deploy.stack_outputs()

    @patch.object(deploy.urllib.request, "urlopen")
    def test_https_verification_uses_default_trust(self, request):
        response = MagicMock()
        response.read.return_value = b'{"status":"ready"}'
        request.return_value.__enter__.return_value = response
        deploy.verify_https(OUTPUTS["PublicIp"])
        request.assert_called_once()
        self.assertEqual(request.call_args.args, ("https://192.0.2.10/health/ready",))
        self.assertTrue(request.call_args.kwargs["context"].check_hostname)
        self.assertEqual(request.call_args.kwargs["context"].verify_mode, deploy.ssl.CERT_REQUIRED)

    @patch.object(deploy, "aws")
    def test_no_secret_input_in_command(self, aws):
        aws.side_effect = ["command-id", json.dumps({
            "Status": "Success", "StandardOutputContent": "HOST DEPLOYMENT PASSED"
        })]
        commands = deploy.remote_commands(OUTPUTS, SHA, f"releases/{SHA}.tar.gz", DIGEST)
        deploy.send_and_wait(OUTPUTS["InstanceId"], commands)
        call = aws.call_args_list[0].args
        params = json.loads(call[call.index("--parameters") + 1])
        self.assertEqual(params["executionTimeout"], ["3600"])
        self.assertNotIn(OUTPUTS["DatabaseSecretArn"], str(params))


if __name__ == "__main__":
    unittest.main()
