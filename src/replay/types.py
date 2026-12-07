"""Shared type definitions for Replay."""

type JSONScalar = str | int | float | bool | None
type JSONValue = JSONScalar | list[JSONValue] | dict[str, JSONValue]
type JSONObject = dict[str, JSONValue]

type HeaderPairs = tuple[tuple[str, str], ...]
