"""Which of the ~900 addresses is meant? Starlette asks them one by one, in order — for every request again; the address
at the end of the list cost more processor time than its answer. The index looks at the first two parts of the path
(/api/quests) and asks only the routers that have such addresses, in the same order, by the same rules.
"""
from typing import Dict, List, Optional, Set, Tuple

from fastapi import APIRouter
from fastapi.routing import iter_route_contexts
from starlette.routing import get_route_path

DEPTH = 2


def _parts(path: str) -> Tuple[str, ...]:
    return tuple([p for p in path.split("/", DEPTH + 2) if p][:DEPTH])


def _key(path: Optional[str]) -> Optional[Tuple[str, ...]]:
    """The first parts of a route's address; None when they are not fixed (a parameter, a mount, something unknown)."""
    parts = _parts(path or "")
    if not path or any("{" in p for p in parts):
        return None
    return parts


class RouteIndex:
    """`RouteIndex(app.router)` — after all routers are included; later additions are noticed by their number."""

    def __init__(self, router: APIRouter):
        self.router, self.full = router, router.middleware_stack
        self.by_key: Dict[Tuple[str, ...], APIRouter] = {}
        self.rest: Optional[APIRouter] = None
        self.size = -1
        router.middleware_stack = self

    def _keys(self, item) -> Optional[Set[Tuple[str, ...]]]:
        keys = set()
        for context in iter_route_contexts([item]):
            key = _key(getattr(context, "path", None))
            if key is None or "Mount" in type(context.original_route).__name__:
                return None
            keys.add(key)
        return keys

    def _build(self) -> None:
        items = [(item, self._keys(item)) for item in self.router.routes]

        def small(key) -> APIRouter:
            router = APIRouter(redirect_slashes=self.router.redirect_slashes, default=self.router.default)
            router.routes.extend(item for item, keys in items if keys is None or key in keys)
            return router
        self.by_key = {key: small(key) for key in set().union(*(keys for _, keys in items if keys))}
        self.rest = small(None)
        self.size = len(self.router.routes)

    def candidates(self, path: str) -> List:
        if self.size != len(self.router.routes):
            self._build()
        return (self.by_key.get(_parts(path)) or self.rest).routes

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] == "lifespan":
            return await self.full(scope, receive, send)
        if self.size != len(self.router.routes):
            self._build()
        scope.setdefault("router", self.router)
        small = self.by_key.get(_parts(get_route_path(scope))) or self.rest
        await small.app(scope, receive, send)
