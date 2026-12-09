"""Produce a CloudFormation template without contacting AWS."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bedrock_agent import CohortFilterSpec
from managed_agent import ACTION_GROUP, FUNCTIONS, INSTRUCTION

FILTER_HELP = (
    "\nFor search_cohort, filters_json must conform to this JSON schema:\n"
    + json.dumps(CohortFilterSpec.model_json_schema(), separators=(",", ":"))
)

template = {
    "AWSTemplateFormatVersion": "2010-09-09",
    "Description": "Herald Health read-only clinical assistant with Amazon Bedrock Agents",
    "Parameters": {
        "FoundationModelId": {
            "Type": "String",
            "Description": "Agent-supported model ID or inference profile ID available to this AWS account and region.",
            "MinLength": 1,
        },
        "ModelResourceArns": {
            "Type": "CommaDelimitedList",
            "Description": "Exact permitted model ARNs in the project selected Region us-east-2.",
        },
    },
    "Resources": {
        "AgentRole": {
            "Type": "AWS::IAM::Role",
            "Properties": {
                "AssumeRolePolicyDocument": {
                    "Version": "2012-10-17",
                    "Statement": [{
                        "Effect": "Allow",
                        "Principal": {"Service": "bedrock.amazonaws.com"},
                        "Action": "sts:AssumeRole",
                        "Condition": {
                            "StringEquals": {"aws:SourceAccount": {"Ref": "AWS::AccountId"}},
                            "ArnLike": {"aws:SourceArn": {"Fn::Sub": "arn:\u0024{AWS::Partition}:bedrock:\u0024{AWS::Region}:\u0024{AWS::AccountId}:agent/*"}},
                        },
                    }],
                },
                "Policies": [{
                    "PolicyName": "InvokeSelectedModels",
                    "PolicyDocument": {
                        "Version": "2012-10-17",
                        "Statement": [{
                            "Effect": "Allow",
                            "Action": ["bedrock:InvokeModel"],
                            "Resource": {"Ref": "ModelResourceArns"},
                        }],
                    },
                }],
            },
        },
        "ClinicalAgent": {
            "Type": "AWS::Bedrock::Agent",
            "Properties": {
                "AgentName": {"Fn::Sub": "\u0024{AWS::StackName}-clinical"},
                "Description": "Review the clinic's daily triage records and history.",
                "AgentResourceRoleArn": {"Fn::GetAtt": ["AgentRole", "Arn"]},
                "FoundationModel": {"Ref": "FoundationModelId"},
                "AutoPrepare": True,
                "IdleSessionTTLInSeconds": 60,
                "Instruction": INSTRUCTION + FILTER_HELP,
                "ActionGroups": [{
                    "ActionGroupName": ACTION_GROUP,
                    "ActionGroupState": "ENABLED",
                    "Description": "Read current patient and cohort records through the Herald Health server.",
                    "ActionGroupExecutor": {"CustomControl": "RETURN_CONTROL"},
                    "FunctionSchema": {
                        "Functions": [{
                            "Name": function["name"],
                            "Description": function["description"],
                            "Parameters": {
                                name: {
                                    "Type": parameter["type"],
                                    "Description": parameter["description"],
                                    "Required": parameter["required"],
                                }
                                for name, parameter in function["parameters"].items()
                            },
                        } for function in FUNCTIONS],
                    },
                }],
            },
        },
        "ClinicalAlias": {
            "Type": "AWS::Bedrock::AgentAlias",
            "Properties": {
                "AgentAliasName": "winslow",
                "AgentId": {"Fn::GetAtt": ["ClinicalAgent", "AgentId"]},
            },
        },
    },
    "Outputs": {
        "AgentId": {"Value": {"Fn::GetAtt": ["ClinicalAgent", "AgentId"]}},
        "AgentAliasId": {"Value": {"Fn::GetAtt": ["ClinicalAlias", "AgentAliasId"]}},
        "AgentAliasArn": {"Value": {"Fn::GetAtt": ["ClinicalAlias", "AgentAliasArn"]}},
    },
}

if __name__ == "__main__":
    destination = Path(__file__).with_name("bedrock-agent.template.json")
    destination.write_text(json.dumps(template, indent=2) + "\n")
    print(f"Created {destination.name}. Upload this file in AWS CloudFormation.")
