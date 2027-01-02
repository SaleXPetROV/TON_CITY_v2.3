"""Помощники для проверок по ТЗ: одноразовая база replica set и инварианты раздела 8.1."""
import asyncio
import os
from uuid import uuid4

import pytest
from motor.motor_asyncio import AsyncIOMotorClient


def rs(coro):
    """Запустить ``coro(db)`` на одноразовой базе replica set и удалить её после теста."""
    url = os.environ.get("GRAM_TEST_MONGO")
    if not url:
        pytest.skip("нужен GRAM_TEST_MONGO — локальный replica set")
    assert url.startswith(("mongodb://127.0.0.1:", "mongodb://localhost:"))

    async def run():
        client = AsyncIOMotorClient(url, serverSelectionTimeoutMS=3000)
        db = client["test_gram_tz_" + uuid4().hex[:20]]
        try:
            assert (await client.admin.command("hello")).get("setName"), "нужен replica set"
            # игра, которая всегда работала на этой версии: платежей «до обновления» нет
            await db.system_status.insert_one({"_id": "deposit_cutoff", "utime": 0, "at": "", "requests_closed": True})
            return await coro(db)
        finally:
            await client.drop_database(db.name)
            client.close()

    return asyncio.run(run())


async def assert_no_negatives(db, collections=("users", "wallet_accounts", "businesses")):
    """Инвариант 8.1: real, bonus, остатки и escrow не уходят ниже нуля."""
    money = ("balance_ton", "bonus_balance", "frozen_city_for_tenders", "available", "escrow",
             "balance_micro", "bonus_micro")
    for name in collections:
        async for doc in db[name].find({}):
            for key in money:
                value = doc.get(key)
                if isinstance(value, (int, float)):
                    assert value >= -1e-9, f"{name}.{key} < 0: {doc.get('id') or doc.get('_id')}"
            stock = doc.get("resources") or (doc.get("storage") or {}).get("items") or {}
            if isinstance(stock, dict):
                for res, qty in stock.items():
                    if isinstance(qty, (int, float)):
                        assert qty >= -1e-9, f"{name}.{res} < 0"
