"""A small memory of this process: «this was already done / is already in the database».

Used to skip a repeated database call that would change nothing. Forgetting is always safe — the call is simply made
again — so the memory is bounded (the oldest entries go first) and may expire.
"""
import time
from collections import OrderedDict
from typing import Hashable, Optional


class Seen:
    def __init__(self, limit: int, ttl: Optional[float] = None):
        self._limit, self._ttl = limit, ttl
        self._at: "OrderedDict[Hashable, float]" = OrderedDict()

    def __contains__(self, key: Hashable) -> bool:
        at = self._at.get(key)
        return at is not None and (self._ttl is None or time.monotonic() - at < self._ttl)

    def add(self, key: Hashable) -> None:
        self._at.pop(key, None)
        self._at[key] = time.monotonic()
        while len(self._at) > self._limit:
            self._at.popitem(last=False)

    def discard(self, key: Hashable) -> None:
        self._at.pop(key, None)

    def clear(self) -> None:
        self._at.clear()
