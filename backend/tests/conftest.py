"""Shared conftest for backend tests.

Ensures the backend module directory is on sys.path so tests can `import promo_service`,
`import telegram_bot`, etc. without depending on a PYTHONPATH env override.
"""
import os
import sys

_BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), os.pardir))
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)


# ── pymongo >= 4.18 passes `sort=` to bulk update builders; mongomock (test-only fake DB)
#    does not accept it yet. Accept and ignore it so the test DB behaves like MongoDB.
try:
    import inspect as _inspect
    from mongomock.collection import BulkOperationBuilder as _BOB
    for _name in ("add_update", "add_replace"):
        _orig = getattr(_BOB, _name, None)
        if _orig and "sort" not in _inspect.signature(_orig).parameters:
            def _wrap(orig):
                def f(self, *a, sort=None, **k):
                    return orig(self, *a, **k)
                return f
            setattr(_BOB, _name, _wrap(_orig))
except Exception:  # pragma: no cover
    pass


# ── Tests that talk to a LIVE MongoDB (MONGO_URL). Without a reachable database they are skipped
#    with a clear reason instead of failing with connection errors (mongomock-based tests still run).
_LIVE_MONGO_FILES = {
    "test_tg_field_unify_and_i18n.py",
    "test_low_resource_tg_dedupe.py",
    "test_zero_lease_fix.py",
    "test_zero_lease_extra_iter2.py",
}
_mongo_ok = None


def _live_mongo_available() -> bool:
    global _mongo_ok
    if _mongo_ok is None:
        try:
            from pymongo import MongoClient
            c = MongoClient(os.environ.get("MONGO_URL", "mongodb://localhost:27017"), serverSelectionTimeoutMS=1500)
            c.admin.command("ping")
            c.close()
            _mongo_ok = True
        except Exception:
            _mongo_ok = False
    return _mongo_ok


def pytest_collection_modifyitems(config, items):
    live = [it for it in items if os.path.basename(str(it.fspath)) in _LIVE_MONGO_FILES]
    if live and not _live_mongo_available():
        import pytest
        mark = pytest.mark.skip(reason="needs a live MongoDB at MONGO_URL")
        for it in live:
            it.add_marker(mark)


# Motor mocks have no transactions. Only in unit tests with an explicit
# mongomock client, let the callback run for its business assertions. Real
# concurrency and rollback cases always use the driver's transaction path.
import pytest


@pytest.fixture(autouse=True)
def mock_only_wallet_session(monkeypatch):
    from core import wallet
    real = wallet.transact

    async def dispatch(db, callback):
        if any(c.__module__ == "mongomock_motor" for c in type(db.client).__mro__):
            return await callback(None)
        return await real(db, callback)

    monkeypatch.setattr(wallet, "transact", dispatch)
