#!/bin/bash
set -euo pipefail
export AWS_REGION=${AWS_REGION:-us-east-1}
export AWS_PAGER=""
outputs=$(aws cloudformation describe-stacks --stack-name piano-god --query 'Stacks[0].Outputs' --output json)
stack_value() {
  python3 -c 'import sys,json; print(next(v["OutputValue"] for v in json.load(sys.stdin) if v["OutputKey"]==sys.argv[1]))' "$1" <<<"$outputs"
}
configure_repo() {
  local repo=$1 service=$2
  gh variable set PIANO_REGION --repo "$repo" --body "$(stack_value Region)"
  gh variable set PIANO_INSTANCE --repo "$repo" --body "$(stack_value InstanceId)"
  gh variable set PIANO_IMAGE --repo "$repo" --body "$(stack_value "${service}Image")"
  gh variable set PIANO_DOCUMENT --repo "$repo" --body "$(stack_value "${service}Release")"
  gh variable set PIANO_ROLE --repo "$repo" --body "$(stack_value "${service}Role")"
}
configure_repo Lindis0804/piano-god Api
configure_repo Lindis0804/piano-god.front-end Web
