"""Check a clinic's Open Wearables settings without loading patient records."""
import argparse
import asyncio
import os
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from dotenv import load_dotenv
from svix.webhooks import Webhook

from device_registry import cloud_choices


async def check(provider):
    settings = ("OPEN_WEARABLES_URL", "OPEN_WEARABLES_API_KEY", "OPEN_WEARABLES_WEBHOOK_SECRET")
    missing = [key for key in settings if not os.getenv(key, "").strip()]
    if missing:
        print("Configure these settings in your project's .env:", ", ".join(missing))
        return 1
    origin = urlsplit(os.environ["OPEN_WEARABLES_URL"])
    if (origin.scheme not in {"https", "http"} or not origin.hostname or origin.username or origin.password
        or origin.query or origin.fragment or origin.path not in {"", "/"}):
        print("Set OPEN_WEARABLES_URL to the service origin, such as https://wearables.example.org.")
        return 1
    if origin.scheme == "http" and origin.hostname not in {"127.0.0.1", "::1", "localhost"}:
        print("Use HTTPS for a remote Open Wearables service.")
        return 1
    try:
        Webhook(os.environ["OPEN_WEARABLES_WEBHOOK_SECRET"])
    except (ValueError, TypeError):
        print("Check the format of OPEN_WEARABLES_WEBHOOK_SECRET in the local .env.")
        return 1
    try:
        async with httpx.AsyncClient(base_url=origin.geturl(), timeout=10,
                headers={"X-Open-Wearables-API-Key": os.environ["OPEN_WEARABLES_API_KEY"]}) as client:
            options = await cloud_choices(client)
    except httpx.HTTPStatusError as exc:
        print(f"Provider discovery returned HTTP {exc.response.status_code}. Check the API origin and key.")
        return 1
    except (httpx.HTTPError, ValueError):
        print("Could not reach or validate Open Wearables provider discovery. Check the service, TLS and API version.")
        return 1
    if not any(row["id"] == provider for row in options):
        print(f"Provider discovery worked. Enable {provider} and configure its OAuth credentials in Open Wearables.")
        return 1
    print(f"Provider discovery passed for {provider}. Next, complete a test patient invitation and verify the first dated reading in Connections.")
    return 0


if __name__ == "__main__":
    load_dotenv(Path(__file__).with_name(".env"))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider", default="oura")
    raise SystemExit(asyncio.run(check(parser.parse_args().provider)))
