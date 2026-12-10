#!/usr/bin/env python3
"""Fill a clinic network's app secrets in AWS Secrets Manager without anyone seeing them.

    python3 fill_secrets.py clinic_winslow_staging            # dry run: lists what it would set
    python3 fill_secrets.py clinic_winslow_staging --apply    # sets every generatable secret that is still empty

Runs in AWS CloudShell (python3 and the aws CLI are already there; for the VAPID pair it uses openssl).
Only secrets that have no value yet are set, so re-running never rotates a live key. Values go straight
from this process to Secrets Manager and are never printed or written to disk. Vendor secrets (Telnyx,
Dexcom, Open Wearables) are listed as "set by hand".
"""
import base64
import json
import os
import secrets
import subprocess
import sys
import tempfile


def fernet() -> str:
    return base64.urlsafe_b64encode(os.urandom(32)).decode()


def token() -> str:
    return secrets.token_urlsafe(48)


def vapid_pair():
    """P-256 key pair in the base64url forms pywebpush and browsers use."""
    with tempfile.TemporaryDirectory() as d:
        key = os.path.join(d, "k.pem")
        subprocess.run(["openssl", "ecparam", "-name", "prime256v1", "-genkey", "-noout", "-out", key], check=True,
                       capture_output=True)
        der = subprocess.run(["openssl", "ec", "-in", key, "-outform", "DER"], check=True, capture_output=True).stdout
    # SEC1 DER: 30 len 02 01 01 04 20 <32-byte private> a0 .. a1 .. 03 42 00 <65-byte public>
    private = der[7:39]
    public = der[-65:]
    b64 = lambda b: base64.urlsafe_b64encode(b).rstrip(b"=").decode()
    return b64(public), b64(private)


GENERATED = {
    "WINSLOW_SESSION_SECRET": token, "WINSLOW_JOB_TOKEN": token, "FORUM_CLINIC_KEY": token,
    "WINSLOW_DELIVERY_KEY": fernet, "WINSLOW_DOCUMENT_KEY": fernet, "WINSLOW_TOKEN_KEY": fernet,
    "WINSLOW_CALENDAR_KEY": fernet,
}
PAIRED = {"WINSLOW_VAPID_PUBLIC_KEY", "WINSLOW_VAPID_PRIVATE_KEY"}


def aws(*args, check=True):
    return subprocess.run(["aws", *args, "--output", "json"], check=check, capture_output=True, text=True)


def has_value(name: str) -> bool:
    """True when the secret has a current version. Reads metadata only, never the value."""
    meta = json.loads(aws("secretsmanager", "describe-secret", "--secret-id", name).stdout)
    return any("AWSCURRENT" in stages for stages in (meta.get("VersionIdsToStages") or {}).values())


def put(name: str, value: str):
    # Passed through a private temp file so the value never appears in the process list.
    with tempfile.NamedTemporaryFile("w", delete=True) as f:
        os.chmod(f.name, 0o600)
        f.write(value)
        f.flush()
        aws("secretsmanager", "put-secret-value", "--secret-id", name, "--secret-string", f"file://{f.name}")


def main(argv) -> int:
    if len(argv) < 2:
        print(__doc__)
        return 2
    clinic, apply = argv[1], "--apply" in argv
    prefix = f"herald/{clinic}/"
    listing = json.loads(aws("secretsmanager", "list-secrets", "--filters", f"Key=name,Values={prefix}").stdout)
    names = sorted(s["Name"] for s in listing["SecretList"])
    if not names:
        print(f"No secrets under {prefix}. Run terraform apply first.")
        return 1
    empty = [n for n in names if not has_value(n)]
    vapid = None
    for name in names:
        short = name[len(prefix):]
        if name not in empty:
            print(f"  has value      {short}")
        elif short in GENERATED or short in PAIRED:
            if apply:
                if short in PAIRED:
                    vapid = vapid or vapid_pair()
                    value = vapid[0] if short == "WINSLOW_VAPID_PUBLIC_KEY" else vapid[1]
                else:
                    value = GENERATED[short]()
                put(name, value)
                print(f"  generated      {short}")
            else:
                print(f"  would generate {short}")
        else:
            print(f"  set by hand    {short}")
    if not apply:
        print("\nDry run. Add --apply to set the generatable ones.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
