"""The answer of a big, often asked page straight to JSON.

FastAPI first walks through every value of the returned dict in Python (`jsonable_encoder`) — a fifth of the processor
time of «Мои бизнесы». `ready(data)` gives the same text; the slow walk remains only for values orjson does not know.
"""
import orjson
from fastapi.encoders import jsonable_encoder
from fastapi.responses import Response


def ready(data) -> Response:
    return Response(orjson.dumps(data, default=jsonable_encoder, option=orjson.OPT_NON_STR_KEYS),
                    media_type="application/json")
