"""Replay framework integrations."""

from replay.integrations.asgi import instrument_asgi
from replay.integrations.fastapi import instrument_fastapi
from replay.integrations.starlette import instrument_starlette

__all__ = [
    "instrument_asgi",
    "instrument_fastapi",
    "instrument_starlette",
]
