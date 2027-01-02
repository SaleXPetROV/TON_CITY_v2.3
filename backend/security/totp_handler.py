"""
TOTP (Time-based One-Time Password) Handler
Implements RFC 6238 TOTP for Google Authenticator / Authy compatibility
"""
import os
import pyotp
import qrcode
import io
import base64
import secrets
import hashlib
import asyncio
from datetime import datetime, timezone, timedelta
from typing import Optional, Dict, Any, Tuple
from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel
import logging
import resend

from core.shared_dict import SharedDict
from .security_service import SecurityService

logger = logging.getLogger(__name__)

# Initialize resend
resend.api_key = os.environ.get("RESEND_API_KEY")
SENDER_EMAIL = os.environ.get("SENDER_EMAIL", "Поддержка Gram City <support@gramcity.games>")


# Pending 2FA-off requests, shared by all processes of the server
pending_disable_requests = SharedDict("totp_disable", 15 * 60)

# ==================== REQUEST MODELS ====================

class TOTPSetupRequest(BaseModel):
    """Request to start TOTP setup"""
    pass

class TOTPVerifyRequest(BaseModel):
    """Verify TOTP code"""
    code: str

class TOTPDisableStartRequest(BaseModel):
    """Start 2FA disable process"""
    pass

class TOTPDisableConfirmRequest(BaseModel):
    """Confirm 2FA disable with both codes"""
    email_code: str
    totp_code: str


# ==================== HELPER FUNCTIONS ====================

def generate_totp_secret() -> str:
    """Generate a new TOTP secret (32 chars, base32)"""
    return pyotp.random_base32(length=32)


def get_totp_uri(secret: str, email: str, issuer: str = "GRAM-City") -> str:
    """Generate TOTP provisioning URI for authenticator apps"""
    totp = pyotp.TOTP(secret)
    return totp.provisioning_uri(name=email, issuer_name=issuer)


def generate_qr_code_base64(uri: str) -> str:
    """Generate QR code as base64 data URL"""
    qr = qrcode.QRCode(
        version=1,
        error_correction=qrcode.constants.ERROR_CORRECT_L,
        box_size=10,
        border=4,
    )
    qr.add_data(uri)
    qr.make(fit=True)
    
    img = qr.make_image(fill_color="black", back_color="white")
    
    buffer = io.BytesIO()
    img.save(buffer, format='PNG')
    buffer.seek(0)
    
    img_base64 = base64.b64encode(buffer.getvalue()).decode()
    return f"data:image/png;base64,{img_base64}"


def verify_totp_code(secret: str, code: str, valid_window: int = 1) -> bool:
    """Verify TOTP code with time drift tolerance.
    Never raises: a malformed/undecryptable secret or bad code → False."""
    try:
        if not secret or not code:
            return False
        totp = pyotp.TOTP(secret)
        return bool(totp.verify(code, valid_window=valid_window))
    except Exception:
        return False


async def send_disable_2fa_email(email: str, code: str):
    """Send email with verification code for 2FA disable"""
    html_content = f"""
    <div style="font-family: Arial, sans-serif; max-width: 480px; margin: 0 auto; background: #0a0a0c; padding: 24px 16px; border-radius: 16px;">
        <div style="text-align: center; margin-bottom: 24px;">
            <h1 style="color: #00F0FF; margin: 0;">GRAM-City</h1>
            <p style="color: #888; margin-top: 8px;">2FA Disable Request</p>
        </div>

        <div style="background: rgba(255, 0, 85, 0.1); border: 1px solid rgba(255, 0, 85, 0.3); border-radius: 12px; padding: 16px; margin-bottom: 20px;">
            <p style="color: #FF0055; margin: 0; font-weight: bold;">Warning!</p>
            <p style="color: #ccc; margin: 8px 0 0 0; font-size: 14px;">
                Someone has requested to disable two-factor authentication for your account.
                If this wasn't you, please ignore this email.
            </p>
        </div>

        <div style="background: rgba(0, 240, 255, 0.1); border: 1px solid rgba(0, 240, 255, 0.3); border-radius: 12px; padding: 20px 8px; text-align: center; margin-bottom: 20px;">
            <p style="color: #888; margin: 0 0 12px 0; font-size: 14px;">Your verification code:</p>
            <div style="font-size: 28px; font-weight: bold; color: #00F0FF; letter-spacing: 4px; font-family: monospace; white-space: nowrap;">
                {code}
            </div>
            <p style="color: #666; margin: 12px 0 0 0; font-size: 12px;">Code is valid for 15 minutes</p>
        </div>

        <p style="color: #666; font-size: 12px; text-align: center;">
            After disabling 2FA, withdrawals will be blocked for 24 hours.
        </p>
    </div>
    """

    params = {
        "from": SENDER_EMAIL,
        "to": [email],
        "subject": "GRAM-City: 2FA Disable Code",
        "html": html_content
    }
    
    try:
        await asyncio.to_thread(resend.Emails.send, params)
        logger.info(f"2FA disable email sent to {email}")
        return True
    except Exception as e:
        logger.error(f"Failed to send 2FA disable email: {e}")
        return False


# ==================== ROUTES ====================

# (REMOVED) the route factory that used to live here was never mounted — the live 2FA / passkey routes are in
# security/security_router.py. Keeping a second, unmounted copy risked re-enabling outdated logic by accident.
