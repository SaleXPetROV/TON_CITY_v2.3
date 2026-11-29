"""One place that decides what an ACCESS token is and whose account it opens.

Several kinds of JWT are signed with the same secret: the access token from login, the Telegram 2FA pre-auth
token (`preauth`), the biometry setup / withdraw tokens (`typ`) and the support-agent token (`aud`). Only the
first one may open the account — every copy of "get the current user" goes through `decode_access_token`.

`find_user_by_sub` resolves the token subject (e-mail, wallet, username or id) and refuses an AMBIGUOUS subject:
if it matches two different accounts (e.g. somebody's nickname equals somebody else's e-mail) nobody is let in,
instead of MongoDB picking one of them.
"""
import logging
from typing import Any, Dict, Optional

import jwt  # PyJWT

logger = logging.getLogger(__name__)

# claims that mark a token as NOT a login token
_NON_ACCESS_CLAIMS = ("preauth", "typ", "aud", "agent_tg_id", "purpose")
SUB_FIELDS = ("wallet_address", "email", "username", "id")


def is_access_payload(payload: Any) -> bool:
    return isinstance(payload, dict) and bool(payload.get("sub")) and not any(payload.get(k) for k in _NON_ACCESS_CLAIMS)


def decode_access_token(token: str, secret: str, algorithm: str = "HS256") -> Dict[str, Any]:
    """Decode and check that this is a login token. Raises jwt.InvalidTokenError otherwise."""
    payload = jwt.decode(token, secret, algorithms=[algorithm])
    if not is_access_payload(payload):
        raise jwt.InvalidTokenError("not an access token")
    return payload


def sub_query(sub: str, fields=SUB_FIELDS) -> Dict[str, Any]:
    return {"$or": [{f: sub} for f in fields]}


async def find_user_by_sub(db, sub: Optional[str], projection: Optional[Dict[str, Any]] = None,
                           fields=SUB_FIELDS) -> Optional[Dict[str, Any]]:
    """The ONE account this subject names, or None (not found / ambiguous)."""
    if not sub or not isinstance(sub, str):
        return None
    docs = await db.users.find(sub_query(sub, fields), projection).limit(2).to_list(2)
    if len(docs) == 1:
        return docs[0]
    if len(docs) > 1:
        logger.warning("[AUTH] token subject matches several accounts — refused (fix the colliding username)")
    return None
