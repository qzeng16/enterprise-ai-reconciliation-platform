#!/usr/bin/env bash
# Run from macOS or Linux with AWS CLI v2. No long-lived AWS keys are used.
set -euo pipefail
export AWS_PAGER=""
STACK=ledgerworks-demo
PROFILE=ledgerworks
REGION=us-east-2
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

aws_cli() {
    aws --profile "$PROFILE" --region "$REGION" --no-cli-pager "$@"
}

stack_state() {
    aws_cli cloudformation describe-stacks --stack-name "$STACK" \
      --query 'Stacks[0].StackStatus' --output text
}

stack_output() {
    aws_cli cloudformation describe-stacks --stack-name "$STACK" \
      --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue | [0]" --output text
}

show_failure() {
    aws_cli cloudformation describe-stack-events --stack-name "$STACK" \
      --query 'StackEvents[?contains(ResourceStatus, `FAILED`)].[LogicalResourceId,ResourceStatus,ResourceStatusReason]' \
      --output table || true
}

show_status() {
    case "$(stack_state)" in
        CREATE_COMPLETE|UPDATE_COMPLETE) ;;
        *) echo "Stack is not complete."; show_failure; return 1 ;;
    esac
    aws_cli cloudformation describe-stacks --stack-name "$STACK" \
      --query 'Stacks[0].{Status:StackStatus,Outputs:Outputs[?OutputKey!=`DatabaseSecretArn`].[OutputKey,OutputValue]}' \
      --output json
    local instance db bucket status checks
    instance="$(stack_output InstanceId)"
    db="$(stack_output DatabaseId)"
    bucket="$(stack_output BucketName)"
    if [[ "$instance" != i-* || "$db" == None || "$bucket" == None ]]; then
        echo "Stack outputs are incomplete. Inspect events before continuing." >&2
        return 1
    fi
    aws_cli ec2 describe-instances --instance-ids "$instance" \
      --query 'Reservations[0].Instances[0].{State:State.Name,Type:InstanceType,IMDS:MetadataOptions.HttpTokens}' --output table
    aws_cli rds describe-db-instances --db-instance-identifier "$db" \
      --query 'DBInstances[0].{State:DBInstanceStatus,Class:DBInstanceClass,Public:PubliclyAccessible,Encrypted:StorageEncrypted}' --output table
    aws_cli s3api get-public-access-block --bucket "$bucket" --output json
    checks="$(aws_cli ec2 describe-instances --instance-ids "$instance" \
      --query 'Reservations[0].Instances[0].State.Name==`"running"` && Reservations[0].Instances[0].MetadataOptions.HttpTokens==`"required"`' --output text)"
    [[ "$checks" == True || "$checks" == true ]] || { echo "EC2 is not running with IMDSv2 required." >&2; return 1; }
    checks="$(aws_cli rds describe-db-instances --db-instance-identifier "$db" \
      --query 'DBInstances[0].DBInstanceStatus==`"available"` && DBInstances[0].PubliclyAccessible==`false` && DBInstances[0].StorageEncrypted==`true`' --output text)"
    [[ "$checks" == True || "$checks" == true ]] || { echo "RDS readiness or security check failed." >&2; return 1; }
    checks="$(aws_cli s3api get-public-access-block --bucket "$bucket" \
      --query 'PublicAccessBlockConfiguration.BlockPublicAcls && PublicAccessBlockConfiguration.IgnorePublicAcls && PublicAccessBlockConfiguration.BlockPublicPolicy && PublicAccessBlockConfiguration.RestrictPublicBuckets' --output text)"
    [[ "$checks" == True || "$checks" == true ]] || { echo "S3 public access block check failed." >&2; return 1; }
    status="$(aws_cli ssm describe-instance-information \
      --filters "Key=InstanceIds,Values=$instance" \
      --query 'InstanceInformationList[0].PingStatus' --output text)"
    printf 'SSM managed instance status: %s\n' "$status"
    if [[ "$status" != Online ]]; then
        echo "SSM may still be registering. Run manage.sh status again in a few minutes." >&2
        return 1
    fi
    echo "Infrastructure verification passed. Application is NOT deployed yet."
}

cmd="${1:-status}"
case "$cmd" in create|status|delete) ;; *) echo "Usage: $0 {create|status|delete}" >&2; exit 2 ;; esac
command -v aws >/dev/null
aws_cli sts get-caller-identity >/dev/null

case "$cmd" in
create)
    # Fail closed on access errors; never create another stack on a retry.
    if state="$(stack_state 2>&1)"; then
        echo "Stack already exists: $state"
        case "$state" in CREATE_COMPLETE|UPDATE_COMPLETE) show_status ;; *) show_failure; exit 1 ;; esac
        exit
    elif [[ "$state" != *"does not exist"* ]]; then
        printf '%s\n' "$state" >&2
        exit 1
    fi

    echo "Checking free-tier eligible instance type, AMI, and database availability..."
    eligible="$(aws_cli ec2 describe-instance-types --instance-types t3.small \
      --query 'InstanceTypes[0].FreeTierEligible' --output text)"
    [[ "$eligible" == True || "$eligible" == true ]] || { echo "t3.small is not marked eligible; stopping."; exit 1; }
    ami="$(aws_cli ssm get-parameter --name /aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64 \
      --query Parameter.Value --output text)"
    eligible="$(aws_cli ec2 describe-images --image-ids "$ami" --owners amazon \
      --query 'Images[0].FreeTierEligible' --output text)"
    [[ "$eligible" == True || "$eligible" == true ]] || { echo "AMI is not marked eligible; stopping."; exit 1; }

    # Choose one available PostgreSQL 17 minor version with a micro/gp3 offering.
    versions="$(aws_cli rds describe-orderable-db-instance-options --engine postgres \
      --db-instance-class db.t4g.micro \
      --query "OrderableDBInstanceOptions[?starts_with(EngineVersion, '17.') && StorageType=='gp3'].EngineVersion" --output text)"
    version="$(printf '%s\n' "$versions" | tr '\t' '\n' | awk '/^17\.[0-9]+$/' | sort -t. -k2,2n | tail -1)"
    [[ "$version" =~ ^17\.[0-9]+$ ]] || { echo "No suitable PostgreSQL 17 option; stopping."; exit 1; }
    zones="$(aws_cli rds describe-orderable-db-instance-options --engine postgres \
      --engine-version "$version" --db-instance-class db.t4g.micro \
      --query "OrderableDBInstanceOptions[?StorageType=='gp3'].AvailabilityZones[].Name" --output text)"
    az_a="$(printf '%s\n' "$zones" | tr '\t' '\n' | sort -u | sed -n '1p')"
    az_b="$(printf '%s\n' "$zones" | tr '\t' '\n' | sort -u | sed -n '2p')"
    [[ "$az_a" =~ ^us-east-2[a-z]$ && "$az_b" =~ ^us-east-2[a-z]$ && "$az_a" != "$az_b" ]] || {
        echo "Two distinct Ohio availability zones are required; stopping." >&2; exit 1;
    }
    ec2_zones="$(aws_cli ec2 describe-instance-type-offerings --location-type availability-zone \
      --filters Name=instance-type,Values=t3.small \
      --query 'InstanceTypeOfferings[].Location' --output text)"
    if ! printf '%s\n' "$ec2_zones" | tr '\t' '\n' | grep -Fxq "$az_a"; then
        echo "Selected zone does not offer t3.small; stopping." >&2; exit 1
    fi
    aws_cli cloudformation validate-template --template-body "file://$HERE/stack.yaml" >/dev/null
    echo "Plan: t3.small / 20 GiB gp3, private db.t4g.micro PostgreSQL $version / 20 GiB,"
    echo "one public IPv4, private S3, IAM role, RDS-managed secret. Region: $REGION."
    echo "No inbound EC2 access, NAT gateway, load balancer, or public database."
    echo "Estimated low-traffic usage: approximately USD 35-40/month BEFORE credits."
    echo "Continue only if AWS Settings still shows Free Plan and sufficient credits."
    printf 'Type FREE to provision this demo stack: '
    read -r confirmation
    [[ "$confirmation" == FREE ]] || { echo "Cancelled; no cloud resources created."; exit 1; }
    if ! aws_cli cloudformation deploy --stack-name "$STACK" \
      --template-file "$HERE/stack.yaml" --capabilities CAPABILITY_IAM \
      --parameter-overrides "AmiId=$ami" "AvailabilityZoneA=$az_a" \
        "AvailabilityZoneB=$az_b" "PostgresVersion=$version" \
      --tags Project=LedgerWorks Environment=demo \
      --no-fail-on-empty-changeset; then
        show_failure
        echo "Creation failed. Inspect rollback status; do not upgrade to a paid plan." >&2
        exit 1
    fi
    show_status
    ;;
status)
    show_status
    ;;
delete)
    echo "This permanently deletes this stack, all its synthetic documents and database."
    echo "Stop any deployed application and export data you need BEFORE continuing."
    state="$(stack_state)"
    echo "Current stack state: $state"
    printf 'Type DELETE ledgerworks-demo to permanently remove it: '
    read -r confirmation
    [[ "$confirmation" == "DELETE ledgerworks-demo" ]] || { echo "Cancelled."; exit 1; }
    # Read the exact physical bucket from the stack, including failed creates
    # that do not have Outputs yet. No bucket outside this stack is targeted.
    bucket="$(aws_cli cloudformation list-stack-resources --stack-name "$STACK" \
      --query "StackResourceSummaries[?LogicalResourceId=='DocumentBucket' && ResourceStatus!='DELETE_COMPLETE'].PhysicalResourceId | [0]" --output text)"
    if [[ "$bucket" != None && -n "$bucket" ]]; then
        [[ "$bucket" == ledgerworks-demo-documentbucket-* ]] || {
            echo "Unexpected generated bucket name; refusing deletion: $bucket" >&2; exit 1;
        }
        # Versioning is disabled by this template. If enabled later, require manual
        # cleanup of versions/delete markers rather than silently leaving objects.
        versioning="$(aws_cli s3api get-bucket-versioning --bucket "$bucket" --query Status --output text)"
        [[ "$versioning" == None ]] || { echo "Versioned bucket requires explicit version cleanup." >&2; exit 1; }
        aws_cli s3 rm "s3://$bucket/" --recursive
    fi
    aws_cli cloudformation delete-stack --stack-name "$STACK"
    aws_cli cloudformation wait stack-delete-complete --stack-name "$STACK"
    echo "CloudFormation stack deleted. Check AWS Settings for remaining usage and credits."
    ;;
esac
