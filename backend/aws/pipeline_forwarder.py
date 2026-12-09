"""EventBridge invokes this Lambda; it calls the application's protected job endpoints.
WINSLOW_APP_ORIGIN: HTTPS origin; JOB_SECRET_ARN: Secrets Manager secret with raw job token.
"""
import json
import os
import urllib.error
import urllib.request

import boto3


def handler(event, context):
    origin = os.environ["WINSLOW_APP_ORIGIN"].rstrip("/")
    if not origin.startswith("https://"):
        raise ValueError("The application origin must use HTTPS")
    token = boto3.client("secretsmanager").get_secret_value(SecretId=os.environ["JOB_SECRET_ARN"])["SecretString"]
    phase = event.get("phase", "prepare")
    if phase not in {"prepare", "digest", "catchup", "dispatch"}:
        raise ValueError("Unknown pipeline phase")
    routes = [("/api/v1/jobs/run-daily-pipeline", {"phase": phase})] if phase != "dispatch" else []
    routes.append(("/api/v1/jobs/dispatch-deliveries", {}))
    for path, payload in routes:
        request = urllib.request.Request(origin + path, data=json.dumps(payload).encode(), method="POST",
            headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                response.read()
        except urllib.error.HTTPError as error:
            # Never include a response containing patient identifiers in Lambda logs.
            raise RuntimeError(f"Herald Health job returned HTTP {error.code}; inspect the operations workspace.") from None
    return {"status": "completed", "phase": phase}
