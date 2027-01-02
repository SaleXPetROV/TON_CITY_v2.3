"""A conflict or an uncertain answer at the commit is retried; the money moves once."""
import asyncio
import os
import uuid

import pytest
from motor.motor_asyncio import AsyncIOMotorClient
from pymongo.errors import OperationFailure

from core import wallet

URL = os.environ.get("GRAM_TEST_MONGO")
pytestmark = pytest.mark.skipif(not URL, reason="needs GRAM_TEST_MONGO (replica set)")


@pytest.mark.parametrize("label, really_committed, calls", [
    ("TransientTransactionError", False, 2),             # the whole operation runs again
    ("UnknownTransactionCommitResult", True, 1),         # only the commit is sent again
])
def test_commit_failure_is_retried_once_applied(label, really_committed, calls, monkeypatch):
    async def run():
        client = AsyncIOMotorClient(URL)
        db = client[f"retry_{uuid.uuid4().hex[:8]}"]
        ran = []
        try:
            await db.users.insert_one({"_id": "u", "n": 0})
            async with await client.start_session() as probe:
                cls = type(probe)
            real, failed = cls.commit_transaction, []

            async def commit(self):
                if not failed:
                    failed.append(1)
                    await (real(self) if really_committed else self.abort_transaction())
                    raise OperationFailure("busy", 112, {"errorLabels": [label]})
                return await real(self)
            monkeypatch.setattr(cls, "commit_transaction", commit)

            async def work(session):
                ran.append(1)
                await db.users.update_one({"_id": "u"}, {"$inc": {"n": 1}}, session=session)
                return "ok"
            assert await wallet.transact(db, work) == "ok"
            assert (len(ran), (await db.users.find_one({"_id": "u"}))["n"]) == (calls, 1)
        finally:
            await client.drop_database(db.name)
    asyncio.run(run())


def test_first_writers_of_a_new_collection_all_succeed():
    async def run():
        client = AsyncIOMotorClient(URL)
        db = client[f"retry_{uuid.uuid4().hex[:8]}"]
        try:
            await asyncio.gather(*(wallet.transact(db, lambda s, i=i: db.fresh.insert_one({"_id": i}, session=s))
                                   for i in range(12)))
            assert await db.fresh.count_documents({}) == 12
        finally:
            await client.drop_database(db.name)
    asyncio.run(run())
