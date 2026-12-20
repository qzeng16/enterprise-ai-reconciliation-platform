# CI-gated cloud deployment and rollback

## Verified starting point

The application was deployed to AWS in Ohio (us-east-2). On the existing
demo stack, the real queue smoke passed against S3, Redis/Celery and RDS:
13 invoice submissions, 6 matched and 7 anomalies. Public HTTPS readiness
returned a connected database, and the administrator signed in through the
browser. These are observed functional results, not load-test metrics.
The default-SNI correction was committed locally and applied to the live
gateway. The next successful release deploys that correction from Git.

## Enable continuous delivery

The stack update adds an OIDC provider, a GitHub deployment role and a
restricted SSM command document. It does not add compute or databases.
Keep the AWS Free Plan and monitor remaining credits. Existing resources
continue consuming credits; builds, artifact storage and requests can
also consume credits. Use the existing stack cleanup procedure when the
demo is no longer needed. Keep credentials and real business data out of
Git. No live LLM calls are enabled in the demo.

1. Run `python infrastructure/aws/test_cd.py -v`.
2. From a signed-in local AWS CLI session, run
   `bash infrastructure/aws/enable_cd.sh`.
3. In GitHub repository Settings > Secrets and variables > Actions >
   Variables, set `AWS_DEPLOY_ROLE_ARN` to the returned role ARN.
4. Commit and push the change to main, and inspect all workflow jobs.

CI tests the backend and frontend, builds the local container stack and
runs a smoke test. Only a successful main-branch workflow with a role
variable configured can obtain short-lived AWS credentials and deploy.
Pull requests do not deploy. The cloud deployment role can publish
release artifacts, invoke only the specified document on the demo EC2,
describe the stack, and read command invocation status. It cannot
retrieve database secrets directly via AWS IAM. The release document
executes trusted main-branch code on the instance, so control of main
is a privileged deployment capability. Restrict write access and review
changes to deployment scripts. No long-lived AWS keys are needed.

The release SHA and checksum are verified; the host builds tagged
images, migrates the database, runs the real queue smoke, and switches
the current release after local readiness. The controller also requires
public HTTPS readiness before marking the workflow successful. This is
a single-instance deployment with a brief interruption during release,
not a zero-downtime or highly available design.

## Rollback

After the first successful CI/CD deployment, the GitHub Actions workflow
**LedgerWorks Rollback** can be manually run on main with the confirmation
`ROLLBACK`. It restores only the previous successful release. It checks
that both version-tagged images exist and that the live database Alembic
revision matches the target image before stopping services. It reuses
persistent data and does not downgrade the database or restore a database
snapshot. Public HTTPS must pass after restoration. To return to the
latest main code, run LedgerWorks CI/CD manually on main.

A failed host deployment attempts the same guarded restoration, but its
CI result remains failed. If schema revisions differ or images are
missing, restoration is refused. External TLS failures do not trigger
automatic rollback; inspect the current release through SSM before
deciding whether to restore it. Do not cancel and immediately rerun a
workflow while its SSM command is still running. The on-host transfer
lock prevents concurrent release changes. Rollback and manual deployments
may experience downtime; the process does not replace a tested database
backup/restore strategy.

Retain the current and previous release images and sources. Inspect
disk usage periodically; release artifacts and old images accumulate.
Do not prune all images or delete volumes on the live host.

## Verification checklist

- [x] Public HTTPS and administrator login, manually verified in Step 4.3.
- [x] Offline release-controller tests (mocked AWS/Docker commands).
- [ ] CloudFormation OIDC update and GitHub role configuration.
- [ ] Actual main-branch CI and AWS CD success.
- [ ] Actual manual rollback and forward deployment.
- [ ] Production monitoring, security review and measured performance.
