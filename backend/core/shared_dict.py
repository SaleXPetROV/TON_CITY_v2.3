"""Short-lived values every process of the server sees: login, reset and e-mail codes, 2FA requests.

They used to live in the memory of one process: with several processes a code asked for in one of them was unknown to
the others, and any restart lost it. Now they are documents of `shared_values`: the key is a keyed hash (no e-mails in
the clear), the value is encrypted with a key derived from the server's secret, MongoDB removes expired ones itself.
"""
import base64
import hashlib
import hmac
import json
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from typing import Any, Dict, Optional

from cryptography.fernet import Fernet, InvalidToken
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

COLLECTION = "shared_values"


@lru_cache(maxsize=1)
def _keys():
    from security_middleware import get_or_generate_jwt_secret
    secret = get_or_generate_jwt_secret().encode()
    enc = hmac.new(secret, b"shared-values:encrypt", hashlib.sha256).digest()
    return Fernet(base64.urlsafe_b64encode(enc)), hmac.new(secret, b"shared-values:key", hashlib.sha256).digest()


def _db():
    from core.database import db
    return db


async def ensure_indexes(db) -> None:
    await db[COLLECTION].create_index("expires_at", expireAfterSeconds=0)


class SharedDict:
    """`await d.set(key, {...}, ttl)`, `await d.get(key)`, `await d.attempt(key)`, `await d.pop(key)`."""

    def __init__(self, name: str, ttl: float = 900):
        self.name, self.ttl = name, ttl

    def _id(self, key: str) -> str:
        return f"{self.name}:" + hmac.new(_keys()[1], f"{self.name}|{key}".encode(), hashlib.sha256).hexdigest()

    def _open(self, doc) -> Optional[Dict[str, Any]]:
        """The value with `attempts` and `expired`, or None."""
        if not doc:
            return None
        try:
            value = json.loads(_keys()[0].decrypt(doc["v"]))
        except (InvalidToken, ValueError):              # the server's secret was changed: old codes are void
            return None
        until = doc["expires_at"]
        until = until if until.tzinfo else until.replace(tzinfo=timezone.utc)
        return {**value, "attempts": doc.get("n", 0), "expired": until <= datetime.now(timezone.utc)}

    async def set(self, key: str, value: Dict[str, Any], ttl: Optional[float] = None) -> None:
        until = datetime.now(timezone.utc) + timedelta(seconds=ttl or self.ttl)
        await _db()[COLLECTION].replace_one(
            {"_id": self._id(key)}, {"v": _keys()[0].encrypt(json.dumps(value).encode()), "n": 0, "expires_at": until}, upsert=True)

    async def get(self, key: str) -> Optional[Dict[str, Any]]:
        return self._open(await _db()[COLLECTION].find_one({"_id": self._id(key)}))

    async def claim(self, key: str, ttl: Optional[float] = None) -> bool:
        """Start a period of `ttl` seconds; False while the previous one lasts. One of several simultaneous callers wins."""
        now = datetime.now(timezone.utc)
        try:
            await _db()[COLLECTION].update_one(
                {"_id": self._id(key), "expires_at": {"$lte": now}},
                {"$set": {"v": _keys()[0].encrypt(b"{}"), "n": 0, "expires_at": now + timedelta(seconds=ttl or self.ttl)}},
                upsert=True)
            return True
        except DuplicateKeyError:
            return False

    async def attempt(self, key: str) -> Optional[Dict[str, Any]]:
        """Like `get`, but first counts one more attempt — atomically, so parallel guesses can't share one count.
        `attempts` in the answer includes this one."""
        return self._open(await _db()[COLLECTION].find_one_and_update(
            {"_id": self._id(key)}, {"$inc": {"n": 1}}, return_document=ReturnDocument.AFTER))

    async def forgive(self, key: str) -> None:
        """Take one counted attempt back (the code was right, the value stays for the next step)."""
        await _db()[COLLECTION].update_one({"_id": self._id(key), "n": {"$gt": 0}}, {"$inc": {"n": -1}})

    async def pop(self, key: str) -> bool:
        """Remove; True for exactly one of several simultaneous callers."""
        return bool((await _db()[COLLECTION].delete_one({"_id": self._id(key)})).deleted_count)
