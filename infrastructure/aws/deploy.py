"""Deploy a committed LedgerWorks release using temporary AWS CLI credentials.

No master password, app password, or AWS credential is included in a remote
command, Git archive, CLI argument, terminal output, or deployment artifact.
"""

from __future__ import annotations

import argparse
import hashlib
import ipaddress
import json
import os
import re
import shlex
import shutil
import socket
import ssl
import subprocess
import tempfile
import time
import urllib.request
from contextlib import contextmanager
from pathlib import Path

PROFILE = "ledgerworks"
REGION = "us-east-2"
STACK = "ledgerworks-demo"
REPO = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
AWS = ["aws", "--profile", PROFILE, "--region", REGION, "--no-cli-pager"]
CA_URL = "https://truststore.pki.rds.amazonaws.com/global/global-bundle.pem"
RELEASE_PATHS = ["backend", "frontend", "infrastructure/nginx", "infrastructure/aws", ".dockerignore"]


def run(*args: str, **kwargs):
    return subprocess.run(args, check=True, cwd=REPO, **kwargs)


def aws(*args: str) -> str:
    # CLI's credential provider handles aws login profiles and refresh.
    return run(*AWS, *args, capture_output=True, text=True).stdout.strip()


def stack_outputs() -> dict[str, str]:
    doc = json.loads(aws("cloudformation", "describe-stacks", "--stack-name", STACK, "--output", "json"))
    stack = doc["Stacks"][0]
    if stack["StackStatus"] not in {"CREATE_COMPLETE", "UPDATE_COMPLETE", "UPDATE_ROLLBACK_COMPLETE"}:
        raise SystemExit(f"Unexpected stack state: {stack['StackStatus']}")
    return {item["OutputKey"]: item["OutputValue"] for item in stack["Outputs"]}


def update_stack() -> None:
    # Existing AMI, AZs and PostgreSQL version use their previous values.
    # Never replace EC2, the DB, or the bucket for a normal deployment.
    template = str(HERE / "stack.yaml")
    print("Updating CloudFormation with application secret, release access and HTTPS ingress...", flush=True)
    aws("cloudformation", "validate-template", "--template-body", f"file://{template}")
    run(*AWS, "cloudformation", "deploy", "--stack-name", STACK, "--template-file", template,
        "--capabilities", "CAPABILITY_IAM", "--parameter-overrides", "EnablePublicHttps=true",
        "--tags", "Project=LedgerWorks", "Environment=demo", "--no-fail-on-empty-changeset")


def secret(arn: str) -> dict:
    return json.loads(aws("secretsmanager", "get-secret-value", "--secret-id", arn,
                          "--query", "SecretString", "--output", "text"))


@contextmanager
def tunnel(instance: str, host: str):
    # libpq uses the original database hostname for TLS verification and
    # hostaddr 127.0.0.1 for the secure SSM tunnel transport.
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    params = json.dumps({"host": [host], "portNumber": ["5432"], "localPortNumber": [str(port)]})
    with tempfile.TemporaryFile() as log:
        process = subprocess.Popen(
            [*AWS, "ssm", "start-session", "--target", instance, "--document-name",
             "AWS-StartPortForwardingSessionToRemoteHost", "--parameters", params],
            cwd=REPO, stdin=subprocess.PIPE, stdout=log, stderr=log,
            start_new_session=True,
        )
        try:
            deadline = time.monotonic() + 60
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    raise RuntimeError("SSM port forwarding exited before becoming ready")
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=1):
                        pass
                except OSError:
                    time.sleep(1)
                else:
                    yield port
                    return
            raise RuntimeError("SSM port forwarding did not become ready")
        finally:
            # Terminate the CLI/plugin process group. Explicitly terminate the
            # AWS session too when the session ID is present in captured logs.
            try:
                import signal
                os.killpg(process.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
            log.seek(0)
            match = re.search(rb"SessionId:\s*([A-Za-z0-9_.@-]+)", log.read())
            if match:
                subprocess.run([*AWS, "ssm", "terminate-session", "--session-id",
                                match.group(1).decode()], stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, check=False)


def public_tls_context():
    try:
        import certifi
    except ImportError:
        return ssl.create_default_context()
    return ssl.create_default_context(cafile=certifi.where())


def initialize_database(outputs: dict[str, str]) -> None:
    import psycopg
    from psycopg import sql

    print("Creating or verifying restricted PostgreSQL login through SSM...", flush=True)
    master = secret(outputs["DatabaseSecretArn"])
    app = secret(outputs["ApplicationSecretArn"])
    if master["username"] != "ledgeradmin" or app["username"] != "ledgerapp":
        raise RuntimeError("Unexpected database secret username")
    if not re.fullmatch(r"[A-Za-z0-9]{48}", app["password"]):
        raise RuntimeError("Unexpected application password format")
    host = outputs["DatabaseHost"]
    with tempfile.TemporaryDirectory() as tmp:
        ca = Path(tmp) / "rds-ca.pem"
        with urllib.request.urlopen(CA_URL, timeout=30, context=public_tls_context()) as response:
            ca.write_bytes(response.read())
        with tunnel(outputs["InstanceId"], host) as port:
            connection = dict(
                host=host, hostaddr="127.0.0.1", port=port,
                dbname="ledgerworks", sslmode="verify-full",
                sslrootcert=str(ca), connect_timeout=10,
            )
            try:
                with psycopg.connect(**connection, user=master["username"],
                                     password=master["password"], autocommit=True) as db:
                    row = db.execute(
                        "SELECT rolcanlogin, rolsuper, rolcreatedb, rolcreaterole, "
                        "rolreplication, rolbypassrls FROM pg_roles WHERE rolname='ledgerapp'"
                    ).fetchone()
                    if row is None:
                        db.execute(sql.SQL(
                            "CREATE ROLE ledgerapp LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE "
                            "NOREPLICATION NOBYPASSRLS PASSWORD {}"
                        ).format(sql.Literal(app["password"])))
                    elif tuple(row) != (True, False, False, False, False, False):
                        raise RuntimeError("Existing ledgerapp role has unexpected elevated privileges")
                    # Synchronize with the generated secret; no password printed.
                    else:
                        db.execute(sql.SQL("ALTER ROLE ledgerapp PASSWORD {}").format(sql.Literal(app["password"])))
                    db.execute("GRANT CONNECT ON DATABASE ledgerworks TO ledgerapp")
                    db.execute("GRANT USAGE, CREATE ON SCHEMA public TO ledgerapp")
                with psycopg.connect(**connection, user="ledgerapp", password=app["password"]) as db:
                    user, ssl = db.execute(
                        "SELECT current_user, ssl FROM pg_stat_ssl WHERE pid=pg_backend_pid()"
                    ).fetchone()
                    if user != "ledgerapp" or not ssl:
                        raise RuntimeError("Database login or TLS verification failed")
            except psycopg.Error as exc:
                # Do not emit server statements, passwords, or DSNs.
                raise RuntimeError(f"Database bootstrap failed ({type(exc).__name__})") from None
    print("Restricted database user and TLS verified.", flush=True)


def release_sha() -> str:
    # Require a reproducible commit, not an untracked working-tree snapshot.
    status = run("git", "status", "--porcelain", "--untracked-files=normal", capture_output=True, text=True).stdout
    if status.strip():
        raise SystemExit("Working tree is not clean. Review and commit project files first.")
    sha = run("git", "rev-parse", "HEAD", capture_output=True, text=True).stdout.strip()
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise RuntimeError("Unexpected Git commit ID")
    paths = run("git", "ls-tree", "-r", "--name-only", "HEAD", "--", *RELEASE_PATHS,
                capture_output=True, text=True).stdout.splitlines()
    for filename in paths:
        parts = Path(filename).parts
        if any(part.startswith(".env") and part not in {".env.example"} for part in parts):
            raise SystemExit("Refusing to archive a tracked environment file")
        if any(part in {"node_modules", ".venv", "__pycache__"} for part in parts):
            raise SystemExit("Refusing to archive development artifacts")
        if Path(filename).suffix.lower() in {".pem", ".key", ".p12", ".pfx"}:
            raise SystemExit("Refusing to archive a tracked private key or certificate")
    for required in ["backend/requirements.txt", "backend/Dockerfile",
                     "frontend/package-lock.json", "frontend/Dockerfile",
                     "infrastructure/aws/host-deploy.sh", "infrastructure/aws/compose.aws.yaml"]:
        if required not in paths:
            raise SystemExit(f"Missing committed deployment file: {required}")
    return sha


def publish_archive(bucket: str, sha: str) -> tuple[str, str]:
    key = f"releases/{sha}.tar.gz"
    with tempfile.TemporaryDirectory() as tmp:
        archive = Path(tmp) / "release.tar.gz"
        run("git", "archive", "--format=tar.gz", f"--output={archive}", sha, "--", *RELEASE_PATHS)
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        aws("s3", "cp", str(archive), f"s3://{bucket}/{key}", "--sse", "AES256", "--only-show-errors")
    return key, digest


def remote_commands(outputs: dict[str, str], sha: str, key: str, digest: str) -> list[str]:
    q = shlex.quote
    bucket = outputs["BucketName"]
    args = " ".join(q(x) for x in [
        sha, bucket, outputs["DatabaseHost"], outputs["ApplicationSecretArn"], outputs["PublicIp"]
    ])
    return [
        "#!/bin/bash",
        "set -euo pipefail",
        "umask 077",
        "export AWS_PAGER= AWS_DEFAULT_REGION=us-east-2",
        "install -d -m 700 /opt/ledgerworks/releases",
        "exec 8>/opt/ledgerworks/transfer.lock",
        "flock -n 8 || { echo 'Another release transfer is running'; exit 1; }",
        "temp=$(mktemp -d /opt/ledgerworks/releases/.incoming.XXXXXX)",
        "trap 'rm -rf \"$temp\"' EXIT",
        f"aws s3 cp {q(f's3://{bucket}/{key}')} \"$temp/release.tar.gz\" --only-show-errors",
        f"printf '%s  %s\\n' {q(digest)} \"$temp/release.tar.gz\" | sha256sum -c -",
        f"target=/opt/ledgerworks/releases/{sha}",
        "mkdir \"$temp/source\"",
        "tar --no-same-owner -xzf \"$temp/release.tar.gz\" -C \"$temp/source\"",
        f"printf '%s\\n' {q(digest)} > \"$temp/source/.archive-sha256\"",
        "if [ -d \"$target\" ]; then cmp \"$target/.archive-sha256\" \"$temp/source/.archive-sha256\"; "
        "else mv \"$temp/source\" \"$target\"; fi",
        f"bash \"$target/infrastructure/aws/host-deploy.sh\" {args}",
    ]


def send_and_wait(instance: str, commands: list[str]) -> None:
    command_id = aws(
        "ssm", "send-command", "--instance-ids", instance, "--document-name", "AWS-RunShellScript",
        "--comment", "LedgerWorks release deployment", "--timeout-seconds", "600",
        "--parameters", json.dumps({"commands": commands, "executionTimeout": ["3600"]}),
        "--query", "Command.CommandId", "--output", "text",
    )
    print(f"SSM deployment command: {command_id}", flush=True)
    deadline = time.monotonic() + 3700
    last = None
    while time.monotonic() < deadline:
        try:
            result = json.loads(aws("ssm", "get-command-invocation", "--command-id", command_id,
                                    "--instance-id", instance, "--output", "json"))
        except subprocess.CalledProcessError as exc:
            if "InvocationDoesNotExist" not in (exc.stderr or ""):
                raise
            time.sleep(5)
            continue
        status = result["Status"]
        if status != last:
            print(f"SSM status: {status}", flush=True)
            last = status
        if status in {"Success", "Failed", "Cancelled", "TimedOut", "Undeliverable", "Terminated"}:
            print(result.get("StandardOutputContent", ""))
            if status != "Success":
                raise RuntimeError(f"Remote deployment {status}; inspect SSM command and host deployment log")
            return
        time.sleep(10)
    raise RuntimeError("SSM deployment wait timed out; inspect command status before retrying")


def verify_https(ip: str) -> None:
    ipaddress.IPv4Address(ip)
    url = f"https://{ip}/health/ready"
    deadline = time.monotonic() + 240
    while time.monotonic() < deadline:
        try:
            # Default verified HTTPS context; do not bypass certificate validation.
            with urllib.request.urlopen(url, timeout=10, context=public_tls_context()) as response:
                body = json.load(response)
            if body.get("status") == "ready":
                print(f"PUBLIC HTTPS VERIFIED: https://{ip}/", flush=True)
                return
        except (OSError, ValueError):
            pass
        time.sleep(10)
    raise RuntimeError("Public TLS/readiness not yet verified; do not sign in until HTTPS passes")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", nargs="?", default="deploy", choices=["deploy", "admin", "verify"])
    args = parser.parse_args()
    if args.action == "verify":
        verify_https(stack_outputs()["PublicIp"])
        return
    if not shutil.which("session-manager-plugin"):
        raise SystemExit("Install the official Session Manager plugin before continuing.")
    if args.action == "admin":
        outputs = stack_outputs()
        print("In the SSM shell, run: sudo bash /opt/ledgerworks/current/infrastructure/aws/admin.sh")
        run(*AWS, "ssm", "start-session", "--target", outputs["InstanceId"])
        return
    sha = release_sha()
    original = stack_outputs()
    update_stack()
    outputs = stack_outputs()
    for resource in ("InstanceId", "DatabaseId", "BucketName"):
        if original[resource] != outputs[resource]:
            raise RuntimeError(f"Unexpected replacement of {resource}; stop and inspect the stack.")
    initialize_database(outputs)
    key, digest = publish_archive(outputs["BucketName"], sha)
    send_and_wait(outputs["InstanceId"], remote_commands(outputs, sha, key, digest))
    verify_https(outputs["PublicIp"])
    print("Cloud deployment verification complete. Create the administrator via deploy.py admin.")


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as exc:
        # Never print the full command arguments or captured secrets.
        raise SystemExit(f"AWS/Git command failed (exit {exc.returncode}). Inspect the operation and retry safely.") from None
    except RuntimeError as exc:
        raise SystemExit(str(exc)) from None
