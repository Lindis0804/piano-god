"""Render a CloudFormation template without credentials or local application data."""
import json
from pathlib import Path

SERVICES = {
    "Api": ("piano-god", 1484431275),
    "Web": ("piano-god.front-end", 1495040056),
}
ISSUER = "token.actions.githubusercontent.com"
RELEASE = Path(__file__).with_name("release.sh").read_text()
resources = {}
outputs = {}


def resource(name, kind, **properties):
    resources[name] = {"Type": "AWS::" + kind, "Properties": properties}
    return {"Ref": name}


def attr(name, key):
    return {"Fn::GetAtt": [name, key]}


def sub(text):
    return {"Fn::Sub": text}


def allow(actions, arn):
    return {"Effect": "Allow", "Action": actions, "Resource": arn}


def policy(statements):
    return {"Version": "2012-10-17", "Statement": statements}


def role(name, trust, statements, **extra):
    return resource(
        name, "IAM::Role", AssumeRolePolicyDocument=policy([{"Effect": "Allow", **trust}]),
        Policies=[{"PolicyName": "Piano", "PolicyDocument": policy(statements)}], **extra,
    )


def output(key, value):
    outputs[key] = {"Value": value}


provider = resource("GithubProvider", "IAM::OIDCProvider",
                    Url="https://" + ISSUER, ClientIdList=["sts.amazonaws.com"])
resources["GithubProvider"].update(Condition="NewProvider", DeletionPolicy="Retain")
provider_arn = {"Fn::If": ["NewProvider", provider, {"Ref": "ExistingProvider"}]}
repositories = []
for service in SERVICES:
    name = service + "Image"
    resource(name, "ECR::Repository", ImageTagMutability="IMMUTABLE",
             LifecyclePolicy={"LifecyclePolicyText": json.dumps({"rules": [{
                 "rulePriority": 1, "selection": {"tagStatus": "any",
                  "countType": "imageCountMoreThan", "countNumber": 10},
                 "action": {"type": "expire"}
             }]})})
    resources[name]["DeletionPolicy"] = "Retain"
    repositories.append(attr(name, "Arn"))

host_role = role(
    "HostRole", {"Principal": {"Service": "ec2.amazonaws.com"}, "Action": "sts:AssumeRole"},
    [allow("ecr:GetAuthorizationToken", "*"),
     allow(["ecr:BatchCheckLayerAvailability", "ecr:GetDownloadUrlForLayer",
            "ecr:BatchGetImage"], repositories)],
    ManagedPolicyArns=["arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"],
)
profile = resource("Profile", "IAM::InstanceProfile", Roles=[host_role])
group = resource("SecurityGroup", "EC2::SecurityGroup", VpcId={"Ref": "Vpc"},
                 GroupDescription="Piano via SSM only, no inbound ports")
bootstrap = """#!/bin/bash
set -euo pipefail
dnf install -y docker
systemctl enable --now docker amazon-ssm-agent
docker network create piano
install -d -o 10001 -g 10001 -m 0700 /var/lib/piano
umask 077
python3 -c 'import secrets; print("DJANGO_SECRET_KEY=" + secrets.token_urlsafe(48))' > /etc/piano.env
"""
host = resource(
    "Host", "EC2::Instance", ImageId={"Ref": "Ami"}, InstanceType="t3.small",
    CreditSpecification={"CPUCredits": "standard"}, IamInstanceProfile=profile,
    NetworkInterfaces=[{"AssociatePublicIpAddress": True, "DeviceIndex": "0",
                        "SubnetId": {"Ref": "Subnet"}, "GroupSet": [group]}],
    MetadataOptions={"HttpTokens": "required", "HttpPutResponseHopLimit": 1},
    BlockDeviceMappings=[{"DeviceName": "/dev/xvda", "Ebs": {
        "VolumeType": "gp3", "VolumeSize": 20, "Encrypted": True, "DeleteOnTermination": False}}],
    UserData={"Fn::Base64": bootstrap}, Tags=[{"Key": "Name", "Value": "piano-god"}],
)
output("InstanceId", host)
output("Region", {"Ref": "AWS::Region"})

for service, (repo, repo_id) in SERVICES.items():
    image = service + "Image"
    # Only the digest is supplied by Actions. The repository and script are fixed here.
    command = {"Fn::Join": ["", [
        "bash -s -- " + service.lower() + " ", attr(image, "RepositoryUri"),
        " ", {"Ref": "AWS::Region"}, " '{{ Digest }}' <<'END_RELEASE'\n",
        RELEASE, "\nEND_RELEASE",
    ]]}
    document = resource(
        service + "Release", "SSM::Document", DocumentType="Command",
        UpdateMethod="NewVersion", Content={
            "schemaVersion": "2.2", "description": "Deploy Piano " + service,
            "parameters": {"Digest": {"type": "String", "allowedPattern": "^sha256:[a-f0-9]{64}$"}},
            "mainSteps": [{"action": "aws:runShellScript", "name": "Release",
                           "inputs": {"timeoutSeconds": "900", "runCommand": [command]}}],
        },
    )
    subject = f"repo:Lindis0804@65070980/{repo}@{repo_id}:ref:refs/heads/main"
    role(service + "Role", {
        "Principal": {"Federated": provider_arn}, "Action": "sts:AssumeRoleWithWebIdentity",
        "Condition": {"StringEquals": {ISSUER + ":aud": "sts.amazonaws.com",
                                        ISSUER + ":sub": subject}},
    }, [
        allow("ecr:GetAuthorizationToken", "*"),
        allow(["ecr:InitiateLayerUpload", "ecr:UploadLayerPart", "ecr:CompleteLayerUpload",
               "ecr:BatchCheckLayerAvailability", "ecr:PutImage", "ecr:DescribeImages",
               "ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer"], attr(image, "Arn")),
        allow("ssm:SendCommand", [
            sub("arn:aws:ec2:${AWS::Region}:${AWS::AccountId}:instance/${Host}"),
            sub("arn:aws:ssm:${AWS::Region}:${AWS::AccountId}:document/${" + service + "Release}"),
        ]),
        allow("ssm:GetCommandInvocation", "*"),
    ])
    output(service + "Role", attr(service + "Role", "Arn"))
    output(service + "Image", attr(image, "RepositoryUri"))
    output(service + "Release", document)

print(json.dumps({
    "AWSTemplateFormatVersion": "2010-09-09",
    "Description": "Piano God - single EC2 host, per-repo ECR and SSM deployments",
    "Parameters": {
        "Vpc": {"Type": "AWS::EC2::VPC::Id"},
        "Subnet": {"Type": "AWS::EC2::Subnet::Id"},
        "Ami": {"Type": "AWS::EC2::Image::Id"},
        "ExistingProvider": {"Type": "String", "Default": ""},
    },
    "Conditions": {"NewProvider": {"Fn::Equals": [{"Ref": "ExistingProvider"}, ""]}},
    "Resources": resources, "Outputs": outputs,
}, indent=2))
