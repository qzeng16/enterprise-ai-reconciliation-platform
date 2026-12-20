# AWS demo infrastructure (Step 4.2)

This stack creates the cloud foundation, not the application deployment.
Run with a verified AWS Free Plan project, the temporary CLI profile
`ledgerworks`, and the assigned region `us-east-2`. Do not upgrade the
account to deploy this demo. Only synthetic data is permitted.

## Architecture

- Single dedicated VPC with one public application subnet and two private
  database subnets in different availability zones.
- One Amazon Linux 2023 x86-64 EC2 t3.small instance, 20 GiB encrypted gp3
  system disk, standard burst credits, one Elastic IP. No inbound ports
  are opened. Connect using Systems Manager, not SSH or static keys.
- RDS PostgreSQL 17 db.t4g.micro, Single-AZ, 20 GiB encrypted gp3,
  a one-day automated backup window, and no public access. PostgreSQL
  traffic is allowed only from the application security group.
- Private S3 bucket with encryption, blocked public access, TLS-only
  bucket policy, and no object versioning (for inexpensive synthetic-data
  cleanup). The EC2 role can read, write and delete only document objects
  under `documents/`; it also supports SSM management.
- RDS manages its master password in Secrets Manager. The application
  instance intentionally has no permission to read the master secret.
  Provision a dedicated application database role and secret in the
  deployment milestone; never put database credentials in Git, stack
  outputs, shell history, or public logs.
- No load balancer, NAT Gateway, managed Redis or multi-AZ database.
  Redis and application containers will run on EC2. CloudWatch application
  logs and metrics, HTTPS, CD, and rollback are future deployment work.

## Cost guardrails

Before creating anything, check AWS Settings: Free Plan, positive available
credits, and zero amount due. Standard EC2/RDS compute, EBS/RDS storage,
one public IPv4 address, one secret, S3 operations/storage and data transfer
consume credits. An indicative low-traffic estimate is USD 35–40 per
30-day month before credits, not a quote or service charge cap. Actual usage
and pricing vary. The Free Plan ends at credit exhaustion or its expiration;
do not upgrade automatically. No external LLM API is enabled by this stack.

## Provision and verify

From the repository root:

```bash
bash infrastructure/aws/manage.sh create
```

The script checks instance and AMI Free Tier eligibility, available RDS
versions and zones, and CloudFormation template syntax. It asks for an
explicit confirmation after displaying the configuration and cost estimate.
Stack creation may take 10–25 minutes or longer. CloudFormation's normal
rollback is enabled. Re-running create for an existing stack only checks
its status rather than replacing resources.

```bash
bash infrastructure/aws/manage.sh status
```

Expected: stack CREATE_COMPLETE, EC2 running with IMDSv2 required, RDS
available/private/encrypted, all S3 public access blocks enabled, and SSM
Online. SSM can take a few minutes after stack creation. No public app is
serving yet. If creation fails, inspect the stack's failed events before
attempting changes. A restriction of the AWS Free Plan is not a reason
to upgrade it.

## Teardown (destructive)

Stop the deployed application first, if present. Export any data you
need. For disposable synthetic data only:

```bash
bash infrastructure/aws/manage.sh delete
```

This asks for confirmation, empties only this stack's S3 bucket, deletes
the CloudFormation stack and waits for its deletion. RDS uses explicit
Delete policies, so data is permanently destroyed without a final snapshot.
Do not run this when you want to preserve data. Additional resources created
outside this stack in later steps must be cleaned up separately. Check
AWS Settings after deletion. Stopping compute instances is not equivalent
to deletion: retained disks, secrets and IPv4 addresses may consume credits;
a stopped RDS instance can restart automatically after seven days.

## Decision record / status

CloudFormation groups the resources and their dependencies so provisioning
and teardown are repeatable. This deliberately trades high availability for
cost; one compute instance and a Single-AZ database are single points of
failure. Production rollout requires TLS, a least-privilege database user,
runtime secret handling, container deployment, CI/CD, monitoring, measured
recovery and security verification. Local template/CLI checks are not
evidence of live provisioning. Record actual results after deployment.
