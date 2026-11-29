"""
Passkey (WebAuthn) Handler
Implements FIDO2/WebAuthn for passwordless authentication and transaction verification
"""
import os
import secrets
import base64
import json
from datetime import datetime, timezone
from typing import Optional, Dict, Any, List
from fastapi import APIRouter, HTTPException, Depends, Request
from pydantic import BaseModel
import logging

# WebAuthn library
from webauthn import (
    generate_registration_options,
    verify_registration_response,
    generate_authentication_options,
    verify_authentication_response,
    options_to_json
)
from webauthn.helpers import (
    bytes_to_base64url,
    base64url_to_bytes
)
from webauthn.helpers.structs import (
    AuthenticatorSelectionCriteria,
    UserVerificationRequirement,
    ResidentKeyRequirement,
    AuthenticatorAttachment,
    PublicKeyCredentialDescriptor,
    AuthenticatorTransport
)

from .security_service import SecurityService

logger = logging.getLogger(__name__)


# WebAuthn Configuration
# RP_ID and ORIGIN are resolved PER REQUEST from the incoming `Request` so that
# Passkey works on whatever public domain the app is currently served from
# (gramcity.games in prod, *.preview.emergentagent.com in preview, localhost in
# dev) without manual env-var configuration. The optional env vars below act as
# overrides if you ever need to pin them.
RP_NAME = "GRAM City"
_RP_ID_OVERRIDE = os.environ.get("WEBAUTHN_RP_ID", "").strip()
_ORIGIN_OVERRIDE = os.environ.get("WEBAUTHN_ORIGIN", "").strip()


def _resolve_webauthn_context(request: Request) -> tuple[str, str]:
    """Return (rp_id, origin) for the current request.

    - rp_id = hostname WITHOUT port and scheme (e.g. "gramcity.games").
    - origin = full scheme://host (e.g. "https://gramcity.games").
    - Respects X-Forwarded-Proto / X-Forwarded-Host set by nginx so the values
      match what the browser actually sees, not the internal 127.0.0.1:8001.
    - If WEBAUTHN_RP_ID / WEBAUTHN_ORIGIN are set in .env they win.
    """
    if _RP_ID_OVERRIDE and _ORIGIN_OVERRIDE:
        return _RP_ID_OVERRIDE, _ORIGIN_OVERRIDE

    forwarded_proto = request.headers.get("x-forwarded-proto")
    forwarded_host = request.headers.get("x-forwarded-host") or request.headers.get("host")
    scheme = forwarded_proto or request.url.scheme or "https"
    host_with_port = forwarded_host or request.url.netloc
    # rp_id MUST NOT include the port — strip it.
    host = host_with_port.split(":")[0]
    origin = f"{scheme}://{host_with_port}"
    rp_id = _RP_ID_OVERRIDE or host
    return rp_id, (_ORIGIN_OVERRIDE or origin)


# Store challenges temporarily (in production use Redis with TTL)
pending_challenges: Dict[str, Dict[str, Any]] = {}


# ==================== REQUEST MODELS ====================

class PasskeyRegisterStartRequest(BaseModel):
    """Request to start passkey registration"""
    device_name: Optional[str] = "My Device"

class PasskeyRegisterFinishRequest(BaseModel):
    """Finish passkey registration with authenticator response"""
    credential: Dict[str, Any]
    device_name: Optional[str] = "My Device"

class PasskeyAuthStartRequest(BaseModel):
    """Start passkey authentication"""
    pass

class PasskeyAuthFinishRequest(BaseModel):
    """Finish passkey authentication"""
    credential: Dict[str, Any]

class PasskeyDeleteRequest(BaseModel):
    """Delete a passkey"""
    passkey_id: str


# ==================== HELPER FUNCTIONS ====================

def create_challenge() -> str:
    """Generate a random challenge"""
    return secrets.token_hex(32)


# ==================== ROUTES ====================

# (REMOVED) the route factory that used to live here was never mounted — the live 2FA / passkey routes are in
# security/security_router.py. Keeping a second, unmounted copy risked re-enabling outdated logic by accident.
