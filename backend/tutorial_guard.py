"""Restrict economic writes during the interactive tour. Reads bypass this middleware."""
import logging

from jwt import PyJWTError
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

from auth_cookie import extract_token
from core.auth_tokens import decode_access_token, find_user_by_sub
from tutorial_steps import is_write_blocked_during_tutorial

logger = logging.getLogger(__name__)


class TutorialGuardMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, db, secret_key: str, algorithm: str = "HS256"):
        super().__init__(app)
        self.db = db
        self.secret_key = secret_key
        self.algorithm = algorithm

    async def dispatch(self, request, call_next):
        if not is_write_blocked_during_tutorial(request.method, request.url.path):
            return await call_next(request)

        # Match CookieOrBearer exactly, including its precedence on mixed requests.
        token = extract_token(request)
        if not token:
            return await call_next(request)  # route authentication handles anonymous clients
        try:
            sub = decode_access_token(token, self.secret_key, self.algorithm)["sub"]
        except PyJWTError:
            return JSONResponse({"detail": "Invalid token"}, status_code=401)
        try:
            user = await find_user_by_sub(self.db, sub, {
                "_id": 0, "tutorial_active": 1, "tutorial_status": 1,
                "tutorial_legacy_review.pending": 1,
            })
        except Exception:
            logger.exception("Could not verify tutorial state for an economic operation")
            return JSONResponse({"detail": "tutorial_check_unavailable"}, status_code=503)
        if user is None:
            return JSONResponse({"detail": "Invalid session"}, status_code=401)
        if user.get("tutorial_status") == "in_progress" or user.get("tutorial_active"):
            return JSONResponse({
                "detail": "tutorial_action_blocked",
                "message": "Finish the tutorial to use this action.",
            }, status_code=403)
        if (user.get("tutorial_legacy_review") or {}).get("pending"):
            return JSONResponse({"detail": "tutorial_inventory_review_required"}, status_code=409)
        return await call_next(request)
