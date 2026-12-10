"""Single-clinic Cognito login. Demo mode is synthetic-only and never production auth."""
import asyncio
import base64
import hashlib
import hmac
import os
import secrets
from functools import lru_cache
from urllib.parse import urlencode, urlparse

import httpx
import jwt
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from itsdangerous import URLSafeTimedSerializer, BadSignature

router = APIRouter(tags=["Authentication"])


def demo_mode():
    return os.getenv("WINSLOW_AUTH_MODE", "demo") == "demo"


def clinic_id():
    return os.getenv("WINSLOW_CLINIC_ID", "clinic_sj_sports_med")


def public_url():
    value = os.getenv("WINSLOW_PUBLIC_URL", "http://localhost:3000" if demo_mode() else "").rstrip("/")
    parsed = urlparse(value)
    if not parsed.netloc or parsed.path or parsed.query or parsed.fragment or parsed.username or (parsed.scheme != "https" and not (demo_mode() and parsed.hostname in {"localhost", "127.0.0.1"})):
        raise HTTPException(503, "Configure WINSLOW_PUBLIC_URL with the HTTPS application origin.")
    return value


def check_origin(request):
    # Cookies require a same-origin browser POST. Non-browser jobs use their own bearer key.
    if request.method not in {"GET", "HEAD", "OPTIONS"} and request.headers.get("origin") != public_url():
        raise HTTPException(403, "Use this application's own page to submit this request.")


def require_operator(request):
    if not getattr(request.state, "staff", None):
        raise HTTPException(401, "Clinician sign-in is required.")
    return request.state.staff


@lru_cache(maxsize=4)
def jwks(issuer):
    return jwt.PyJWKClient(issuer + "/.well-known/jwks.json", lifespan=300, timeout=10)


def verify_cognito_id_token(token):
    issuer = os.environ["COGNITO_ISSUER"].rstrip("/")
    if not issuer.startswith("https://cognito-idp.") or ".amazonaws.com/" not in issuer:
        raise ValueError("Invalid Cognito issuer")
    claims = jwt.decode(token, jwks(issuer).get_signing_key_from_jwt(token).key, algorithms=["RS256"],
                        audience=os.environ["COGNITO_CLIENT_ID"], issuer=issuer,
                        options={"require": ["exp", "iat", "sub", "token_use"]})
    if claims["token_use"] != "id" or claims.get("custom:clinic_id") != clinic_id():
        raise ValueError("Not authorized for this clinic")
    return claims


def validate_id_token(token):
    from clinician_sessions import resolve_role_from_groups
    claims = verify_cognito_id_token(token)
    role = resolve_role_from_groups(claims.get("cognito:groups", []))
    if role is None:
        raise ValueError("Not authorized for this clinic")
    return {"clinic_id": clinic_id(), "clinician_id": claims["sub"], "name": claims.get("name", "Clinician"), "role": role}


# Patient-session routes with ids in the path; each checks the patient cookie itself.
PATIENT_PREFIXES = ("/api/v1/patient/assessments", "/api/v1/patient/my-labs", "/api/v1/patient/dexcom")
PUBLIC = {"/connect", "/check-in", "/api/v1/onboarding/exchange", "/api/v1/patient/session",
          "/api/v1/patient/consent", "/api/v1/patient/providers", "/api/v1/patient/refresh-connections", "/api/v1/patient/import-history", "/api/v1/patient/device-link", "/api/v1/patient/mobile-pairing", "/api/v1/mobile/exchange",
          "/api/v1/patient/check-in", "/api/v1/patient/revoke", "/api/v1/webhooks/open-wearables",
          "/api/v1/mobile/spot-observations", "/api/v1/mobile/status", "/api/v1/mobile/band/daily-summary",
          "/api/v1/patient/my-data", "/api/v1/patient/language", "/api/v1/patient/notes", "/api/v1/patient/messages", "/api/v1/patient/assistant",
          "/api/v1/portal/sign-in-link", "/api/v1/clinic/branding", "/healthz", "/api/v1/dexcom/callback"}


async def auth_middleware(request, call_next):
    path = request.url.path
    try:
        if path in PUBLIC or path.startswith(("/assets/", "/auth/")) or path.startswith(PATIENT_PREFIXES) \
                or (path.startswith("/api/v1/lab-feeds/") and path.endswith("/messages")) \
                or path.startswith("/api/v1/forum-hub/"):  # feed token / clinic key checked in their handlers
            response = await call_next(request)
        elif path in {"/api/v1/jobs/run-daily-pipeline", "/api/v1/jobs/dispatch-deliveries", "/api/v1/jobs/sync-schedule", "/api/v1/jobs/sync-labs", "/api/v1/jobs/sync-dexcom", "/api/v1/jobs/poll-lab-feeds"}:
            expected = os.getenv("WINSLOW_JOB_TOKEN", "")
            if len(expected) < 32 or not hmac.compare_digest(request.headers.get("authorization", ""), "Bearer " + expected):
                raise HTTPException(401, "A valid pipeline job token is required.")
            response = await call_next(request)
        else:
            if demo_mode():
                request.state.staff = {"clinic_id": clinic_id(), "clinician_id": os.getenv("WINSLOW_CLINICIAN_ID", "dr_patel_01"), "name": os.getenv("WINSLOW_CLINICIAN_NAME", "Dr. Patel"), "role": os.getenv("WINSLOW_DEMO_ROLE", "admin")}
            else:
                token = request.cookies.get("winslow_staff", "")
                if not token:
                    if path in {"/", "/operations"}:
                        return RedirectResponse("/auth/login", status_code=303)
                    raise HTTPException(401, "Sign in to your clinic workspace.")
                try:
                    request.state.staff = await asyncio.to_thread(validate_id_token, token)
                except (jwt.PyJWTError, ValueError, KeyError) as error:
                    raise HTTPException(401, "Your clinic session is invalid or expired. Sign in again.") from error
                from staff import is_deactivated
                if await is_deactivated(request.state.staff["clinician_id"]):
                    raise HTTPException(401, "Your access to this clinic workspace has been turned off.")
                check_origin(request)
                # This deployment serves one clinic. Reject caller-controlled tenant/author overrides.
                values = dict(request.query_params)
                if request.headers.get("content-type", "").startswith("application/json"):
                    try:
                        body = await request.json()
                        if isinstance(body, dict):
                            values.update(body)
                    except ValueError:
                        pass
                if values.get("clinic_id", clinic_id()) != clinic_id():
                    raise HTTPException(403, "Clinic does not match your session.")
                if values.get("clinician_id", request.state.staff["clinician_id"]) != request.state.staff["clinician_id"]:
                    raise HTTPException(403, "Clinician does not match your session.")
                if "/preferences/" in path and path.rsplit("/", 1)[-1] != request.state.staff["clinician_id"]:
                    raise HTTPException(403, "Preferences belong to another clinician.")
            response = await call_next(request)
    except HTTPException as error:
        response = JSONResponse({"detail": error.detail}, status_code=error.status_code)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    return response


def flow_serializer():
    secret = os.getenv("WINSLOW_SESSION_SECRET", "")
    if len(secret) < 32:
        raise HTTPException(503, "Configure the session signing secret.")
    return URLSafeTimedSerializer(secret, salt="cognito-pkce")


def cognito_domain():
    value = os.getenv("COGNITO_DOMAIN", "").rstrip("/")
    parsed = urlparse(value)
    if parsed.scheme != "https" or not parsed.netloc or parsed.path:
        raise HTTPException(503, "Configure the Cognito hosted login domain.")
    return value


@router.get("/auth/login")
async def login():
    state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    response = RedirectResponse(cognito_domain() + "/oauth2/authorize?" + urlencode({
        "client_id": os.environ["COGNITO_CLIENT_ID"], "response_type": "code", "scope": "openid profile",
        "redirect_uri": public_url() + "/auth/callback", "state": state,
        "code_challenge": challenge, "code_challenge_method": "S256"}), status_code=303)
    response.set_cookie("winslow_flow", flow_serializer().dumps({"state": state, "verifier": verifier}), max_age=600, httponly=True, secure=True, samesite="lax", path="/auth")
    return response


@router.get("/auth/callback")
async def callback(request: Request, code: str = "", state: str = ""):
    try:
        flow = flow_serializer().loads(request.cookies.get("winslow_flow", ""), max_age=600)
        if not state or not hmac.compare_digest(state, flow["state"]):
            raise ValueError("state mismatch")
        async with httpx.AsyncClient(timeout=15) as client:
            result = await client.post(cognito_domain() + "/oauth2/token", data={"grant_type": "authorization_code", "client_id": os.environ["COGNITO_CLIENT_ID"], "code": code, "code_verifier": flow["verifier"], "redirect_uri": public_url() + "/auth/callback"})
            result.raise_for_status()
            token = result.json()["id_token"]
        signed_in = await asyncio.to_thread(validate_id_token, token)
    except (BadSignature, ValueError, KeyError, httpx.HTTPError, jwt.PyJWTError) as error:
        raise HTTPException(401, "Sign-in could not be completed. Start again at /auth/login.") from error
    from staff import is_deactivated, mark_signed_in
    if await is_deactivated(signed_in["clinician_id"]):
        raise HTTPException(401, "Your access to this clinic workspace has been turned off.")
    await mark_signed_in(signed_in["clinician_id"])
    response = RedirectResponse("/", status_code=303)
    response.set_cookie("winslow_staff", token, max_age=3600, httponly=True, secure=True, samesite="lax")
    response.delete_cookie("winslow_flow", path="/auth")
    return response


@router.post("/auth/logout")
async def logout(request: Request):
    check_origin(request)
    response = JSONResponse({"status": "signed_out"})
    response.delete_cookie("winslow_staff")
    return response
