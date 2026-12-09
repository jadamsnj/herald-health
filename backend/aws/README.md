# Connect the clinical assistant to Amazon Bedrock

The Herald Health source includes an Amazon Bedrock Agents integration, a clinical-assistant screen, and a CloudFormation template. Before credentials and an agent alias are configured, the assistant labels its answers as a local preview.

## Connect an existing local demo with Bedrock Converse

Use `aws sts get-caller-identity --profile Winslow --region us-east-2` to verify the signed-in profile. In the project’s `.env`, set `AWS_PROFILE=Winslow`, `AWS_REGION=us-east-2`, and `BEDROCK_ASSISTANT_MODEL_ID=amazon.nova-lite-v1:0`. The profile needs permission to call `bedrock:InvokeModel` on the model. Restart the app and test the chat with fictional patient records.

The Python service passes Bedrock only the chart tools allowed by the app. Clinic and report date are fixed by the request handler. Direct tool results exclude phone numbers and free-text check-in and outreach notes. Neither the scheduler nor the model credentials need to run in Docker for Mac setup.

## Bedrock Agents Classic for existing customers

AWS closed Classic sign-ups. The CloudFormation template below targets accounts that already have access to Classic. For the local direct chat setup, use the Converse settings above.

## Set up AWS access

Follow the AWS Agent Toolkit setup instructions with your chosen CLI profile. This project uses the new AWS experience and the selected Region us-east-2. Confirm it in AWS Settings, View all projects, Overview, Additional Info, Region.

The official setup instructions are at https://raw.githubusercontent.com/aws/agent-toolkit-for-aws/refs/heads/main/setup-instructions/setup.md.

Complete the browser sign-in and toolkit wizard yourself. The toolkit's configuration and catalog service use us-east-1. Herald Health's regional resources belong in us-east-2.

Use the toolkit's Bedrock agent skill and confirm the project's current plan and model availability before deploying. AWS credentials and deployment have not been verified as part of the local code tests.

## Review the deployment

The file bedrock-agent.template.json defines an agent service role, a managed Bedrock agent, a read-only action group, and an alias. It requires a model ID and the exact model ARNs the role may invoke. Choose an agent-supported model available within us-east-2 for this project.

The role's model-invocation policy is limited to the ModelResourceArns input. The action group uses RETURN_CONTROL, which lets Herald Health execute the database lookups and return their results to the agent.

Creating the stack changes your AWS project and permits model calls. Review the template and model costs before deployment. AWS CloudFormation returns AgentId and AgentAliasId in the stack's Outputs.

If you edit the prompts or function definitions in managed_agent.py, regenerate the template with `python aws/build_template.py`. Update the agent alias to point at the intended prepared agent version after changing the agent.

## Configure Herald Health

After creating the agent and alias, put the corresponding values in your local .env file.

```dotenv
AWS_REGION=us-east-2
AWS_PROFILE=your-chosen-profile
BEDROCK_AGENT_ID=your-agent-id
BEDROCK_AGENT_ALIAS_ID=your-alias-id
```

The application's AWS principal needs bedrock:InvokeAgent on the specific alias ARN from the stack outputs. Deployment permissions belong to the principal creating the stack. The agent service role is used by Bedrock to invoke the selected model.

Restart FastAPI after editing .env. In Herald Health, open Clinical assistant and ask which patients are action required. Errors from a configured AWS integration appear in the interface.

Each question starts a new Bedrock session and uses the selected report date. State the full patient name in each question. Read-only tools provide cohort search, a patient's daily record, and 7–30 days of history.

The application's clinic scopes the tools. Its existing demo authentication limitations still apply. Use the synthetic sample records while setting up and testing the integration.

## References

- Bedrock return control https://docs.aws.amazon.com/bedrock/latest/userguide/agents-returncontrol.html
- Agent service role https://docs.aws.amazon.com/bedrock/latest/userguide/agents-permissions.html
- CloudFormation agent resource https://docs.aws.amazon.com/AWSCloudFormation/latest/TemplateReference/aws-resource-bedrock-agent.html


## v2.3 morning scheduler

`morning-pipeline.template.json` creates EventBridge schedules, an HTTP-forwarding Lambda, scoped execution roles, an encrypted dead-letter queue, and Lambda async failure routing. It requires an existing publicly reachable HTTPS Herald Health app and a Secrets Manager secret containing the raw job token. It does not deploy the application, Cognito, Open Wearables, SES identities or patient data storage. Schedules default to DISABLED.

With authenticated AWS CLI credentials in us-east-2, deploy the reviewed template using `aws cloudformation deploy --region us-east-2 --template-file aws/morning-pipeline.template.json --stack-name winslow-morning-pipeline --capabilities CAPABILITY_IAM --parameter-overrides AppOrigin=https://YOUR-APP JobSecretArn=YOUR-SECRET-ARN ScheduleState=DISABLED`. Inspect the stack, test the Forwarder Lambda with `{"phase":"prepare"}`, and confirm the run in Connections. Then update ScheduleState to ENABLED. Both Scheduler delivery errors and Lambda execution failures route to the dead-letter queue. Monitor that queue and the app's partial runs. If a customer-managed KMS key protects the secret, add the required scoped kms:Decrypt permission to the Lambda role.

The forwarder has a 120-second HTTP timeout and a five-minute Lambda limit. For cohorts whose measured batch exceeds that, move orchestration to a durable queue/worker workflow before increasing patient volume. This release removes redundant per-patient clinic rescoring but does not claim a 5,000-patient performance benchmark. No AWS stack was deployed as part of the demo release.
