"""CI-gated deployment with OIDC credentials and a constrained SSM document."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import tempfile
import time
from pathlib import Path

from deploy import REPO, RELEASE_PATHS, release_sha, verify_https


def aws(*args: str) -> str:
    # GitHub's configure-aws-credentials exports temporary credentials.
    # For local troubleshooting, use AWS_PROFILE=ledgerworks.
    return subprocess.run(
        ["aws", "--region", "us-east-2", "--no-cli-pager", *args],
        cwd=REPO, check=True, capture_output=True, text=True,
    ).stdout.strip()


def outputs() -> dict:
    stack = json.loads(aws("cloudformation", "describe-stacks", "--stack-name",
                           "ledgerworks-demo", "--output", "json"))["Stacks"][0]
    if stack["StackStatus"] not in {"CREATE_COMPLETE", "UPDATE_COMPLETE"}:
        raise RuntimeError("CloudFormation stack is not ready")
    values = {o["OutputKey"]: o["OutputValue"] for o in stack["Outputs"]}
    if not all(values.get(k) for k in ("InstanceId", "BucketName", "ReleaseDocumentName", "PublicIp")):
        raise RuntimeError("CD infrastructure is missing; run enable_cd.sh first")
    return values


def upload(bucket: str, sha: str) -> str:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "release.tar.gz"
        subprocess.run(["git", "archive", "--format=tar.gz", f"--output={path}",
                        sha, "--", *RELEASE_PATHS], cwd=REPO, check=True)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        # Private, encrypted, small single-object upload. No list/read/delete
        # permission is granted to the GitHub role.
        aws("s3api", "put-object", "--bucket", bucket, "--key",
            f"releases/{sha}.tar.gz", "--body", str(path),
            "--server-side-encryption", "AES256")
    return digest


def release_parameters(action: str, sha: str = "", digest: str = "") -> dict:
    if action == "rollback":
        if sha or digest:
            raise ValueError("Rollback does not accept arbitrary release targets")
        return {"Operation": ["rollback"]}
    if action != "deploy" or not re.fullmatch(r"[a-f0-9]{40}", sha) or not re.fullmatch(r"[a-f0-9]{64}", digest):
        raise ValueError("Invalid release identifier or checksum")
    return {"Operation": ["deploy"], "ReleaseSha": [sha], "ArchiveDigest": [digest]}


def execute(config: dict, params: dict) -> str:
    command_id = aws(
        "ssm", "send-command", "--instance-ids", config["InstanceId"],
        "--document-name", config["ReleaseDocumentName"], "--timeout-seconds", "600",
        "--comment", "LedgerWorks CI/CD", "--parameters", json.dumps(params),
        "--query", "Command.CommandId", "--output", "text",
    )
    print(f"SSM release command: {command_id}", flush=True)
    deadline = time.monotonic() + 3700
    last = ""
    while time.monotonic() < deadline:
        try:
            result = json.loads(aws("ssm", "get-command-invocation", "--command-id", command_id,
                                    "--instance-id", config["InstanceId"], "--output", "json"))
        except subprocess.CalledProcessError as exc:
            if "InvocationDoesNotExist" not in (exc.stderr or ""):
                raise
            time.sleep(5)
            continue
        status = result["Status"]
        if status != last:
            print(f"SSM release status: {status}", flush=True)
            last = status
        if status == "Success":
            log = result.get("StandardOutputContent", "")
            print(log)
            return log
        if status in {"Cancelled", "Failed", "TimedOut", "Cancelling", "Undeliverable", "Terminated"}:
            print(result.get("StandardOutputContent", ""))
            raise RuntimeError(f"SSM release {status}. Inspect command and root-only host logs.")
        time.sleep(10)
    raise RuntimeError("SSM release still running or timed out. Inspect its command ID before retrying.")


def require_marker(action: str, log: str, sha: str = "") -> None:
    if action == "deploy":
        if f"HOST DEPLOYMENT PASSED: {sha}" not in log or "REAL QUEUE SMOKE PASSED" not in log:
            raise RuntimeError("Host deployment or real queue smoke marker missing")
    elif not re.search(r"ROLLBACK PASSED: [a-f0-9]{40}", log):
        raise RuntimeError("Rollback did not confirm a specific release")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["deploy", "rollback"])
    args = parser.parse_args()
    ref = os.environ.get("GITHUB_REF")
    if ref and ref != "refs/heads/main":
        raise SystemExit("Release workflow must run on main")
    config = outputs()
    sha = ""
    if args.action == "deploy":
        sha = release_sha()
        if os.environ.get("GITHUB_SHA", sha) != sha:
            raise SystemExit("Checked-out commit does not match the CI commit")
        digest = upload(config["BucketName"], sha)
        params = release_parameters("deploy", sha, digest)
    else:
        params = release_parameters("rollback")
    log = execute(config, params)
    require_marker(args.action, log, sha)
    verify_https(config["PublicIp"])
    print(f"CI/CD {args.action.upper()} VERIFIED", flush=True)


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as exc:
        raise SystemExit(f"Deployment command failed (exit {exc.returncode}). Inspect AWS/SSM status.") from None
    except (ValueError, RuntimeError) as exc:
        raise SystemExit(str(exc)) from None
