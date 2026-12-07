"""What the developer says the fixed application should do.

Replay cannot know the correct behaviour from a failure alone, so it never
guesses. A candidate is complete only when the developer supplies this.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

MIN_EXPECTED_STATUS = 200
MAX_EXPECTED_STATUS = 499
MAX_JSON_KEYS = 20

_JSON_KEY = re.compile(r"^[A-Za-z_][A-Za-z0-9_\-]{0,63}$")


@dataclass(frozen=True, slots=True)
class ExpectedBehavior:
    """Developer-confirmed expectation for the replayed request.

    ``status_code`` must be 200-499. A 5xx expectation is refused: a test
    that expects the server to fail would lock the bug in, and a weak
    "anything below 500" check cannot tell a fix from a different bug.
    ``json_keys`` are top-level keys the JSON response must contain.
    """

    status_code: int
    json_keys: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        status = self.status_code
        if isinstance(status, bool) or not isinstance(status, int):
            raise ValueError("expected status must be an integer")
        if status >= 500:
            raise ValueError(
                "expected status must be below 500: a test that expects a "
                "server error would lock the bug in. Give the status the "
                "fixed application should return, such as 422."
            )
        if status < MIN_EXPECTED_STATUS:
            raise ValueError(
                f"expected status must be between {MIN_EXPECTED_STATUS} and {MAX_EXPECTED_STATUS}"
            )

        keys = tuple(self.json_keys)
        if len(keys) > MAX_JSON_KEYS:
            raise ValueError(f"at most {MAX_JSON_KEYS} expected JSON keys are allowed")
        for key in keys:
            if not isinstance(key, str) or not _JSON_KEY.fullmatch(key):
                raise ValueError(
                    "expected JSON keys must start with a letter or "
                    "underscore and contain only letters, digits, '_' "
                    "and '-' (at most 64 characters)"
                )
        if len(set(keys)) != len(keys):
            raise ValueError("expected JSON keys must be unique")
        object.__setattr__(self, "json_keys", keys)

    def to_metadata(self) -> dict[str, object]:
        return {
            "status_code": self.status_code,
            "json_keys": list(self.json_keys),
        }
