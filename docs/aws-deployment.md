# AWS application deployment (Step 4.3)

This milestone updates the existing verified infrastructure stack. No new
EC2 or RDS instance is created. The deploy script confirms those resource
identities do not change. It adds one application credential secret
(approximately USD 0.40 per month before credits), seven-day S3 release
archive retention, and security-group rules for HTTP/HTTPS only.

## Security and architecture

- Amazon Linux 2023 hosts Docker Compose: Caddy, Nginx/React, FastAPI,
  Redis, a Celery worker and the durable dispatcher. The only public
  listening ports are 80 (ACME and redirect) and 443 (HTTPS). Database,
  Redis, API and Docker are never exposed directly. Web health is also
  bound to local loopback for troubleshooting.
- Caddy obtains and renews a publicly trusted short-lived Let's Encrypt
  IP certificate. No domain purchase or paid certificate is required.
  The stable Elastic IP is the demo URL. Never bypass TLS verification.
- The RDS master credential stays off the EC2 instance. The deployer uses
  an authenticated SSM port-forwarding tunnel and TLS server verification
  to create the restricted PostgreSQL account `ledgerapp`. It can perform
  application migrations and data access, not create roles or databases.
  The EC2 role can retrieve only the app database secret and read release
  artifacts. The application's database connection uses `verify-full`.
- The app's generated JWT signing key and database connection settings
  are stored in a root-only file on the encrypted EBS disk. No cloud
  access key is stored. Containers use the EC2 instance profile for S3.
- Source archives come from a specific clean Git commit, exclude tracked
  environment/private-key files, and are verified with SHA-256 on the host.
  The private S3 release archive expires after seven days.
- A 2 GiB swap file helps builds on the small host. Container logs are
  rotated. Redis state and Caddy's certificate storage persist. No LLM API
  is enabled by default (avoids external model costs).
- Single instance, single-AZ database and one worker are intentional
  low-cost demo trade-offs. Not a high-availability production deployment.

## Prerequisites and deploy

Install the official AWS Session Manager plugin (signed macOS installer)
and use the existing profile. Confirm Free Plan and remaining credits.
Review Git changes, commit the project, and run from the root with its
Python virtual environment active:

```bash
python infrastructure/aws/deploy.py deploy
```

This updates CloudFormation using existing parameter values, provisions
the database account, uploads the release, invokes the host setup via
SSM, builds the containers, runs migrations, and runs the real queue smoke
against RDS, Redis/Celery and S3 using synthetic data. It checks the public
TLS certificate and readiness endpoint from the deployer's computer.

The build can take 10–30 minutes, or longer if CPU credits or network are
limited. SSM reports command status and retains its command ID. Full host
build logs are stored at /var/log/ledgerworks/deploy.log (root-only).
Do not print runtime.env or JWT keys.

If the SSM command completed but TLS is still being issued, run:

```bash
python infrastructure/aws/deploy.py verify
```

For first administrator setup, open the SSM shell:

```bash
python infrastructure/aws/deploy.py admin
```

Inside that shell:

```bash
sudo bash /opt/ledgerworks/current/infrastructure/aws/admin.sh
exit
```

Enter the email and a new unique password at the interactive prompts.
Use the exact HTTPS URL from verified output and sign in. Test uploading
the synthetic purchase orders, receipts and invoices, then reconcile.

## Failure and rollback readiness

SSM has no open SSH ports. For host diagnostics, use the admin SSM shell
and inspect the root-only deploy log, service status and bounded container
logs. Do not publish credentials or raw sensitive logs. A failed build
does not stop the previous release before the build succeeds. A failure
after migration or service replacement can interrupt service; do not
automatically downgrade database migrations. The release paths and image
tags are commit-specific, with the last successful and previous release
symlinks retained. CI-gated deployment and explicit safe rollback are
the next delivery milestone. Live deployment and certificate issuance
require actual account verification.

The existing infrastructure teardown command deletes the whole stack,
including the application secret, release artifacts and synthetic data.
Stop the cloud application before destructive cleanup. Never upgrade the
AWS Free Plan just to make this deployment work.
