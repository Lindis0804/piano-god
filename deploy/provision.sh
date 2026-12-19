#!/bin/bash
# Run with bash from any directory. Requires AWS CLI v2 and Python 3.
set -euo pipefail
cd "$(dirname "$0")"
export AWS_REGION=${AWS_REGION:-us-east-1}
export AWS_PAGER=""
stack=piano-god
aws sts get-caller-identity --query Arn --output text
vpc=${PIANO_VPC:-$(aws ec2 describe-vpcs --filters Name=is-default,Values=true --query 'Vpcs[0].VpcId' --output text)}
[[ $vpc == vpc-* ]] || { echo 'Set PIANO_VPC and PIANO_SUBNET' >&2; exit 1; }
subnet=${PIANO_SUBNET:-$(aws ec2 describe-subnets --filters Name=vpc-id,Values="$vpc" Name=default-for-az,Values=true Name=state,Values=available --query 'sort_by(Subnets,&AvailabilityZone)[0].SubnetId' --output text)}
[[ $subnet == subnet-* ]] || { echo 'Set PIANO_SUBNET to a public subnet' >&2; exit 1; }
issuer=token.actions.githubusercontent.com
provider=$(aws iam list-open-id-connect-providers --query "OpenIDConnectProviderList[?ends_with(Arn, '/$issuer')].Arn | [0]" --output text)
if [[ $provider == None ]]; then
  provider=""
else
  clients=$(aws iam get-open-id-connect-provider --open-id-connect-provider-arn "$provider" --query ClientIDList --output text)
  [[ $clients == *sts.amazonaws.com* ]] || { echo 'Existing provider needs sts.amazonaws.com audience' >&2; exit 1; }
fi
template=$(mktemp)
trap 'rm -f "$template"' EXIT
python3 stack.py > "$template"
if existing=$(aws cloudformation describe-stacks --stack-name "$stack" 2>&1); then
  # Preserve the original AMI, subnet and ownership of the OIDC provider on updates.
  args=()
elif [[ $existing == *"does not exist"* ]]; then
  ami=$(aws ssm get-parameter --name /aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64 --query Parameter.Value --output text)
  args=(--parameter-overrides "Vpc=$vpc" "Subnet=$subnet" "Ami=$ami" "ExistingProvider=$provider")
else
  echo "$existing" >&2
  exit 1
fi
aws cloudformation deploy --stack-name "$stack" --template-file "$template" \
  --capabilities CAPABILITY_IAM --no-fail-on-empty-changeset ${args[@]+"${args[@]}"}
host=$(aws cloudformation describe-stacks --stack-name "$stack" \
  --query "Stacks[0].Outputs[?OutputKey=='InstanceId'].OutputValue | [0]" --output text)
for attempt in {1..60}; do
  state=$(aws ssm describe-instance-information --filters "Key=InstanceIds,Values=$host" \
    --query 'InstanceInformationList[0].PingStatus' --output text)
  if [[ $state == Online ]]; then
    echo "SSM online: $host"
    exit 0
  fi
  sleep 10
done
echo "SSM offline: $host, check outbound HTTPS and instance profile" >&2
exit 1
