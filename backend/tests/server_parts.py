"""`from server_parts import server` — the whole API as one object, for tests that call handlers directly or replace
things in them.

The API is split into files (api/*.py), and each keeps its own reference to a shared thing such as `db`. Reading
`server.name` finds it in whichever file has it; setting `server.name` (monkeypatch.setattr included) replaces it in
every file that shares it."""
import importlib
import pkgutil
from pathlib import Path

import api

BACKEND = Path(__file__).resolve().parents[1]


class _Server:
    def _modules(self):
        import server as app_module
        return [app_module] + [importlib.import_module("api." + m.name) for m in pkgutil.iter_modules(api.__path__)]

    def __getattr__(self, name):
        for m in self._modules():
            if name in vars(m):
                return vars(m)[name]
        raise AttributeError(name)

    def __setattr__(self, name, value):
        current = getattr(self, name)
        for m in self._modules():
            if vars(m).get(name) is current:
                setattr(m, name, value)

    def _together(self, name):
        """The routes of one group from every file, as one router for a small test app."""
        from fastapi import APIRouter
        whole = APIRouter()
        for m in self._modules():
            if name in vars(m):
                whole.include_router(vars(m)[name])
        return whole

    @property
    def api_router(self):
        return self._together("api_router")

    @property
    def admin_router(self):
        return self._together("admin_router")


server = _Server()


def source() -> str:
    """The code of server.py and api/*.py together."""
    return "\n".join(p.read_text(encoding="utf-8") for p in [BACKEND / "server.py", *sorted((BACKEND / "api").glob("*.py"))])
