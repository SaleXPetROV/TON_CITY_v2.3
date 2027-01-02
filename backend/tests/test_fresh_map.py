"""A fresh database gets the city map of 478 lots, whoever asks for the map first."""
import asyncio

from mongomock_motor import AsyncMongoMockClient


def test_every_first_reader_creates_the_same_map():
    import city_waves
    from city_island import ensure_island
    from routes import trash

    async def run():
        for i, first in enumerate((ensure_island, trash._get_empty_cell_pool, city_waves.survey)):
            db = AsyncMongoMockClient()[f"fresh{i}"]
            await first(db)
            await ensure_island(db)
            docs = await db.islands.find({}).to_list(None)
            assert [(d["version"], len(d["cells"])) for d in docs] == [("city_v1", 478)], first
    asyncio.run(run())
