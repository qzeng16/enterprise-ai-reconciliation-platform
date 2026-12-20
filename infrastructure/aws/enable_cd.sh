#!/usr/bin/env bash
set -euo pipefail
export AWS_PAGER=""
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
AWS=(aws --profile ledgerworks --region us-east-2 --no-cli-pager)
STACK=ledgerworks-demo
identity() {
    "${AWS[@]}" cloudformation describe-stacks --stack-name "$STACK" \
        --query 'Stacks[0].Outputs[?OutputKey==`InstanceId` || OutputKey==`DatabaseId` || OutputKey==`BucketName`].[OutputKey,OutputValue]' \
        --output text | sort
}
before="$(identity)"
[[ -n "$before" ]]
"${AWS[@]}" cloudformation validate-template --template-body "file://$HERE/stack.yaml" >/dev/null
echo "Enabling OIDC for qzeng16/enterprise-ai-reconciliation-platform main and restricted SSM deployment."
echo "No new compute, database or paid service will be enabled. Keep AWS Free Plan."
"${AWS[@]}" cloudformation deploy --stack-name "$STACK" \
    --template-file "$HERE/stack.yaml" --capabilities CAPABILITY_IAM \
    --parameter-overrides EnableGithubCD=true EnablePublicHttps=true \
    --tags Project=LedgerWorks Environment=demo --no-fail-on-empty-changeset
[[ "$before" == "$(identity)" ]] || { echo "Unexpected resource identity change"; exit 1; }
role="$("${AWS[@]}" cloudformation describe-stacks --stack-name "$STACK" \
    --query 'Stacks[0].Outputs[?OutputKey==`GithubDeployRoleArn`].OutputValue | [0]' --output text)"
[[ "$role" == arn:*:iam::*:role/* ]] || { echo "Deployment role output missing"; exit 1; }
printf '\nSet GitHub Actions repository variable AWS_DEPLOY_ROLE_ARN to:\n%s\n' "$role"
echo "This ARN is an identifier, not an access key or secret."
