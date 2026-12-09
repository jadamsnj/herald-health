"""Start a temporary local clinic with synthetic cuff and scale observations."""
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import time
from urllib.parse import parse_qs, urlsplit

import httpx


ORIGIN = "http://127.0.0.1:3091"
PROJECT = Path(__file__).resolve().parent


def docker(*args):
    return subprocess.check_output(["docker", *args], text=True).strip()


def load_examples(client):
    patient = "pat_01_drift"
    invite = client.post("/api/v1/onboarding/invite", json={"patient_id": patient}).raise_for_status().json()
    token = parse_qs(urlsplit(invite["invite_url"]).fragment)["token"][0]
    client.post("/api/v1/onboarding/exchange", json={"token": token}).raise_for_status()
    session = client.get("/api/v1/patient/session").raise_for_status().json()
    client.post("/api/v1/patient/consent", json={"accepted": True, "version": session["consent_version"]}).raise_for_status()
    examples = [
        ("cuff-1", "blood_pressure", "Test cuff", "2026-12-01T22:00:00-05:00",
         {"systolic": 122, "diastolic": 80, "unit": "mmHg", "quality": "motion flagged"}),
        ("scale-1", "weight", "Test scale", "2026-12-02T04:00:00Z", {"weight": 159.5, "unit": "lb"}),
        ("scale-2", "weight", "Test scale", "2026-12-01T04:30:00Z", {"weight": 72.6, "unit": "kg"}),
    ]
    for event, kind, model, measured, values in examples:
        sample = dict(event_id=event, kind=kind, measured_at=measured,
                      source={"provider": "synthetic", "device_model": model}, **values)
        client.post(f"/api/v1/doctor/patients/{patient}/spot-observations", json=sample).raise_for_status()


def run_clinic(listener):
    password = secrets.token_hex(16)
    container = docker("run", "--rm", "-d", "-p", "127.0.0.1::5432", "-e", "POSTGRES_DB=spot_validation",
                       "-e", f"POSTGRES_PASSWORD={password}", "postgres:16")
    server = None
    try:
        for _ in range(120):
            if subprocess.run(["docker", "exec", container, "pg_isready", "-h", "127.0.0.1"],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
                break
            time.sleep(0.5)
        else:
            raise RuntimeError("Temporary database did not start.")
        port = docker("port", container, "5432/tcp").split(":")[-1]
        env = dict(os.environ, PYTHON_DOTENV_DISABLED="1",
                   DATABASE_URL=f"postgresql+asyncpg://postgres:{password}@127.0.0.1:{port}/spot_validation",
                   WINSLOW_PUBLIC_URL=ORIGIN, WINSLOW_AUTH_MODE="demo", WINSLOW_CLINIC_ID="clinic_sj_sports_med",
                   WINSLOW_DEMO_DATE="2026-12-01", WINSLOW_TIMEZONE="America/New_York",
                   WINSLOW_SCHEDULER_ENABLED="false", WINSLOW_DELIVERY_ENABLED="false",
                   OPEN_WEARABLES_URL="", OPEN_WEARABLES_API_KEY="", BEDROCK_ASSISTANT_MODEL_ID="",
                   BEDROCK_AGENT_ID="", BEDROCK_AGENT_ALIAS_ID="")
        subprocess.run([sys.executable, "seed_winslow_data.py"], cwd=PROJECT, env=env, check=True)
        server = subprocess.Popen([sys.executable, "-m", "uvicorn", "main:app", "--fd", str(listener.fileno())],
                                  pass_fds=(listener.fileno(),), cwd=PROJECT, env=env)
        with httpx.Client(base_url=ORIGIN, headers={"Origin": ORIGIN}, trust_env=False) as client:
            for _ in range(100):
                if server.poll() is not None:
                    raise RuntimeError("Temporary clinic exited before startup.")
                try:
                    client.get("/openapi.json", timeout=0.5).raise_for_status()
                    break
                except (httpx.ConnectError, httpx.ReadTimeout):
                    time.sleep(0.1)
            else:
                raise RuntimeError("Temporary clinic did not start.")
            load_examples(client)
        print(f"Open {ORIGIN}/#patients and select Marcus Vance → Spot measurements. Press Ctrl+C to close.", flush=True)
        server.wait()
    finally:
        if server is not None and server.poll() is None:
            server.terminate()
            server.wait()
        docker("stop", container)


if __name__ == "__main__":
    try:
        with socket.socket() as listener:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.bind(("127.0.0.1", 3091))
            listener.listen()
            run_clinic(listener)
    except KeyboardInterrupt:
        pass
