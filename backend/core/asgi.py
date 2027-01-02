"""Request guards without the price of Starlette's BaseHTTPMiddleware.

BaseHTTPMiddleware runs every request through an extra task, two memory streams and a cancel scope. Nine of them on
top of each other cost more processor time than most answers themselves. `Guard` keeps the familiar
`dispatch(request, call_next)`, but a guard first says by the bare scope whether the request concerns it at all
(`applies`): for all the others the next application is called directly, at no cost.
"""
from starlette.middleware.base import BaseHTTPMiddleware

WRITES = ("POST", "PUT", "PATCH", "DELETE")


class Guard(BaseHTTPMiddleware):
    def applies(self, scope) -> bool:
        """May this request need `dispatch`? Only cheap looks at the path, method and headers."""
        return True

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not self.applies(scope):
            await self.app(scope, receive, send)
        else:
            await super().__call__(scope, receive, send)


def header(scope, name: bytes):
    """One request header (`name` in lower case) as text, or None."""
    for k, v in scope.get("headers") or ():
        if k == name:
            return v.decode("latin-1")
    return None
