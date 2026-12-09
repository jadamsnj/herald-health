import os
import unittest
from datetime import date
from unittest.mock import AsyncMock, patch

import boto3
from botocore.stub import Stubber

from bedrock_assistant import DIRECT_MODE, SYSTEM, TOOL_CONFIG, _converse, assistant_configuration, run_bedrock_assistant


REPORT_DATE = date(2026, 12, 1)
CONFIG = {"model_id": "amazon.nova-lite-v1:0", "region": "us-east-2", "mode": DIRECT_MODE}


def response(reason, content):
    return {"stopReason": reason, "output": {"message": {"role": "assistant", "content": content}}}


class BedrockAssistantTests(unittest.IsolatedAsyncioTestCase):
    async def test_sdk_loop_excludes_contact_and_notes(self):
        sdk = boto3.client("bedrock-runtime", region_name="us-east-2", aws_access_key_id="test", aws_secret_access_key="test")
        self.addCleanup(sdk.close)
        arguments = {"patient_name": "Hannah Kim", "filters_json": "{}"}
        question = "Review Hannah Kim."
        user = {"role": "user", "content": [{"text": f"Report date: {REPORT_DATE}\nQuestion: {question}"}]}
        tool = response("tool_use", [{"toolUse": {
            "name": "search_cohort", "toolUseId": "use_one", "input": arguments,
        }}])
        execute = AsyncMock(return_value={
            "report_date": REPORT_DATE,
            "patients": [{"full_name": "Hannah Kim", "phone_e164": "omitted", "checkin_note": "omitted"}]
        })
        result_message = {"role": "user", "content": [{"toolResult": {
            "toolUseId": "use_one",
            "content": [{"json": {
                "report_date": REPORT_DATE.isoformat(), "patients": [{"full_name": "Hannah Kim"}],
            }}],
        }}]}
        expected = {
            "modelId": CONFIG["model_id"], "system": [{"text": SYSTEM}],
            "toolConfig": TOOL_CONFIG, "inferenceConfig": {"maxTokens": 1000, "temperature": 0.1},
        }
        with Stubber(sdk) as stub, patch("bedrock_assistant.boto3.client", return_value=sdk):
            stub.add_response("converse", {**tool, "usage": {"inputTokens": 1, "outputTokens": 1, "totalTokens": 2},
                "metrics": {"latencyMs": 1}}, {**expected, "messages": [user]})
            answer = response("end_turn", [{"text": "Hannah Kim's record was retrieved."}])
            stub.add_response("converse", {**answer, "usage": {"inputTokens": 1, "outputTokens": 1, "totalTokens": 2},
                "metrics": {"latencyMs": 1}}, {**expected, "messages": [user, tool["output"]["message"], result_message]})
            result = await run_bedrock_assistant(question, REPORT_DATE, execute, CONFIG)
            stub.assert_no_pending_responses()
        execute.assert_awaited_once_with("search_cohort", arguments)
        self.assertEqual(result["mode"], DIRECT_MODE)
        self.assertIn("Hannah Kim", result["answer"])

    async def test_model_cannot_request_a_write_or_override_the_clinic(self):
        requested = response("tool_use", [
            {"toolUse": {"name": "delete_patient", "toolUseId": "bad_one", "input": {}}},
            {"toolUse": {"name": "get_patient_record", "toolUseId": "bad_two",
                         "input": {"patient_id": "p1", "clinic_id": "outside"}}},
        ])
        execute = AsyncMock()
        with patch("bedrock_assistant._converse", side_effect=[requested, response(
            "end_turn", [{"text": "Invented chart details"}],
        )]):
            output = await run_bedrock_assistant("Review a patient.", REPORT_DATE, execute, CONFIG)
        execute.assert_not_awaited()
        self.assertNotIn("Invented", output["answer"])
        self.assertEqual(output["actions_used"], [])

    def test_configuration_is_explicit(self):
        with patch.dict(os.environ, {"BEDROCK_AGENT_ID": "", "BEDROCK_AGENT_ALIAS_ID": "",
                                    "BEDROCK_ASSISTANT_MODEL_ID": "", "BEDROCK_SUMMARY_MODEL_ID": "other"}):
            self.assertEqual(assistant_configuration()["mode"], "local")
        with patch.dict(os.environ, {"BEDROCK_AGENT_ID": "", "BEDROCK_AGENT_ALIAS_ID": "",
                                    "BEDROCK_ASSISTANT_MODEL_ID": CONFIG["model_id"]}):
            self.assertEqual(assistant_configuration()["mode"], DIRECT_MODE)
        with patch.dict(os.environ, {"BEDROCK_AGENT_ID": "ABCDEFGHIJ", "BEDROCK_AGENT_ALIAS_ID": "ABCDEFGHIJ",
                                    "BEDROCK_ASSISTANT_MODEL_ID": CONFIG["model_id"]}):
            self.assertEqual(assistant_configuration()["mode"], "bedrock_agent")
