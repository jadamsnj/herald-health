"""Run the read-only Clinical Assistant with Bedrock Converse."""
import asyncio
import json
import os
from contextlib import closing

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from bedrock_agent import CohortFilterSpec
from managed_agent import AgentUnavailable, FUNCTIONS, INSTRUCTION, agent_configuration

DIRECT_MODE = "bedrock_converse"
MAX_TURNS = 5


def assistant_configuration():
    config = agent_configuration()
    from hipaa import phi_to_cloud_ai_allowed
    model = os.getenv("BEDROCK_ASSISTANT_MODEL_ID", "").strip() if phi_to_cloud_ai_allowed() else ""
    if model and not config["configured"]:
        return {**config, "configured": True, "mode": DIRECT_MODE, "model_id": model}
    return config


def _tool_config():
    tools = []
    for function in FUNCTIONS:
        properties = {
            name: {"type": parameter["type"], "description": parameter["description"]}
            for name, parameter in function["parameters"].items()
        }
        if function["name"] == "search_cohort":
            properties["patient_name"] = {
                "type": "string",
                "description": "Exact full name or patient ID, if the clinician names a patient.",
            }
        tools.append({"toolSpec": {
            "name": function["name"],
            "description": function["description"],
            "inputSchema": {"json": {
                "type": "object",
                "properties": properties,
                "required": [name for name, parameter in function["parameters"].items() if parameter["required"]],
                "additionalProperties": False,
            }},
        }})
    return {"tools": tools}


SYSTEM = INSTRUCTION + """
For a named patient, use search_cohort with patient_name and filters_json set to '{}'.
For a cohort, encode supported filters as a JSON string in filters_json.
Never send instructions to the app or use any tool to make changes.
If the tools return an error or no records, report that limitation clearly.
Cohort filter schema:
""" + json.dumps(CohortFilterSpec.model_json_schema(), separators=(",", ":"))

TOOL_CONFIG = _tool_config()
TOOL_SCHEMAS = {
    tool["toolSpec"]["name"]: tool["toolSpec"]["inputSchema"]["json"]
    for tool in TOOL_CONFIG["tools"]
}
EXCLUDED_FIELDS = {"phone_e164", "checkin_note", "latest_attempt", "note"}


def _minimize_result(value):
    if isinstance(value, dict):
        return {key: _minimize_result(item) for key, item in value.items() if key not in EXCLUDED_FIELDS}
    if isinstance(value, list):
        return [_minimize_result(item) for item in value]
    return value


def _converse(config, messages):
    try:
        with closing(boto3.client(
            "bedrock-runtime",
            region_name=config["region"],
            config=Config(connect_timeout=5, read_timeout=25, retries={"total_max_attempts": 1}),
        )) as client:
            return client.converse(
                modelId=config["model_id"],
                messages=messages,
                system=[{"text": SYSTEM}],
                toolConfig=TOOL_CONFIG,
                inferenceConfig={"maxTokens": 1000, "temperature": 0.1},
            )
    except (BotoCoreError, ClientError) as exc:
        raise AgentUnavailable(
            "Amazon Bedrock could not answer. Check your AWS sign-in and this model's access in the configured region."
        ) from exc


async def run_bedrock_assistant(question, target_date, execute_action, config):
    messages = [{"role": "user", "content": [{"text": f"Report date: {target_date.isoformat()}\nQuestion: {question}"}]}]
    used_actions = []
    grounded = False

    for _ in range(MAX_TURNS):
        response = await asyncio.to_thread(_converse, config, messages)
        message = response.get("output", {}).get("message") or {}
        contents = message.get("content") or []
        reason = response.get("stopReason")
        if reason != "tool_use":
            if reason not in {"end_turn", "stop_sequence"}:
                raise AgentUnavailable("Amazon Bedrock could not finish this answer. Try a narrower question.")
            answer = "\n".join(block["text"] for block in contents if block.get("text")).strip()
            if not grounded:
                answer = "I couldn't retrieve records for that question. Try an exact patient name or ask for the watch list on this report date."
            if not answer:
                raise AgentUnavailable("Amazon Bedrock returned an empty answer. Try again.")
            return {"answer": answer, "mode": DIRECT_MODE, "actions_used": used_actions}

        requests = [block["toolUse"] for block in contents if "toolUse" in block]
        request_ids = [tool.get("toolUseId") for tool in requests]
        if not 1 <= len(requests) <= 4 or not all(request_ids) or len(set(request_ids)) != len(request_ids):
            raise AgentUnavailable("Amazon Bedrock requested an invalid set of chart tools.")

        results = []
        for tool in requests:
            name = tool.get("name")
            arguments = tool.get("input")
            schema = TOOL_SCHEMAS.get(name)
            if (
                schema is None
                or not isinstance(arguments, dict)
                or set(arguments) - schema["properties"].keys()
                or set(schema["required"]) - arguments.keys()
            ):
                result = {"error": "Unsupported action or invalid tool arguments."}
            else:
                result = await execute_action(name, arguments)
                used_actions.append(name)
                grounded |= "error" not in result

            # Convert DB types such as timestamps to JSON values the SDK accepts.
            payload = json.loads(json.dumps(_minimize_result(result), default=str))
            # Nova only accepts the tool status field for specific models.
            results.append({"toolResult": {
                "toolUseId": tool["toolUseId"], "content": [{"json": payload}],
            }})

        messages.extend([message, {"role": "user", "content": results}])

    raise AgentUnavailable("The assistant reached its chart lookup limit. Ask a narrower question.")
