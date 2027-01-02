"""The process's MongoDB client: PyMongo's own asyncio driver behind the calls the game's code is written with.

Motor sends every database call through a thread pool. While the event loop is busy each of those threads waits for the
interpreter lock, twice per call: with 24 players at once that was 2.5 times fewer calls per second for 2.7 times the
CPU. PyMongo's asyncio driver has no threads. Two calls differ from Motor, and the classes here keep Motor's form:

    cursor = coll.aggregate([...])          # no `await`; async for / .to_list()
    async with await client.start_session() as s: ...

`client()` is one pool per process (the web server, the background jobs); scripts may make their own with `connect()`.
"""
import asyncio
import os

from pymongo import AsyncMongoClient
from pymongo.asynchronous.collection import AsyncCollection
from pymongo.asynchronous.cursor import AsyncCursor
from pymongo.asynchronous.database import AsyncDatabase


class _Cursor(AsyncCursor):
    async def to_list(self, length=None):
        if length == 0:
            return []
        # «the first 50» must be said to the database too: otherwise it prepares the next 16 MB of rows nobody reads
        if length and self._id is None and not self._retrieved and not (0 < abs(self._limit) <= length):
            self._limit = length
        return await super().to_list(length)


class _LazyCursor:
    """A server call that answers with a cursor: sent when the first row is asked for."""

    def __init__(self, call):
        self._call, self._cursor = call, None

    async def _open(self):
        if self._cursor is None:
            self._cursor = await self._call()
        return self._cursor

    def __await__(self):
        return self._open().__await__()

    def __aiter__(self):
        return self

    async def __anext__(self):
        return await (await self._open()).__anext__()

    async def to_list(self, length=None):
        cursor = await self._open()
        return [] if length == 0 else await cursor.to_list(length)

    async def close(self):
        if self._cursor is not None:
            await self._cursor.close()


class Collection(AsyncCollection):
    def __getitem__(self, name):
        return Collection(self.database, f"{self.name}.{name}")

    def find(self, *args, **kwargs):
        return _Cursor(self, *args, **kwargs)

    def aggregate(self, *args, **kwargs):
        call = super().aggregate
        return _LazyCursor(lambda: call(*args, **kwargs))

    def list_indexes(self, *args, **kwargs):
        call = super().list_indexes
        return _LazyCursor(lambda: call(*args, **kwargs))


class Database(AsyncDatabase):
    def __getitem__(self, name):
        return Collection(self, name)

    def get_collection(self, name, *args, **kwargs):
        c = super().get_collection(name, *args, **kwargs)
        return Collection(self, name, False, c.codec_options, c.read_preference, c.write_concern, c.read_concern)


class Client(AsyncMongoClient):
    def __getitem__(self, name):
        return Database(self, name)

    def get_database(self, name=None, *args, **kwargs):
        d = super().get_database(name, *args, **kwargs)
        return Database(self, d.name, d.codec_options, d.read_preference, d.write_concern, d.read_concern)

    async def start_session(self, *args, **kwargs):
        return super().start_session(*args, **kwargs)

    async def _get_topology(self):
        # The driver belongs to one event loop. A finished loop (a script or a test with several asyncio.run) frees it.
        if self._loop is not None and self._loop.is_closed() and self._loop is not asyncio.get_running_loop():
            self._loop, self._opened = None, False
            self._init_background()
        return await super()._get_topology()


def _number(name, default):
    return int(os.environ.get(name) or default)


def connect(url=None, **options):
    """A new client with the project's settings; each can be changed in the environment."""
    defaults = {
        "maxPoolSize": _number("MONGO_MAX_POOL_SIZE", 60),
        "minPoolSize": _number("MONGO_MIN_POOL_SIZE", 5),
        "maxIdleTimeMS": 60000,
        "waitQueueTimeoutMS": 10000,
        "serverSelectionTimeoutMS": _number("MONGO_SERVER_SELECTION_TIMEOUT_MS", 5000),
        "connectTimeoutMS": 10000,
        "retryWrites": True,
    }
    # Compression pays only when the database is on another computer: here it costs CPU on every answer.
    if os.environ.get("MONGO_COMPRESSORS"):
        defaults["compressors"] = os.environ["MONGO_COMPRESSORS"]
        defaults["zlibCompressionLevel"] = _number("MONGO_ZLIB_LEVEL", 1)
    return Client(url or os.environ["MONGO_URL"], **{**defaults, **options})


_client = None


def client():
    global _client
    if _client is None:
        _client = connect()
    return _client
