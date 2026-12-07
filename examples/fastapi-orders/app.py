"""A small FastAPI orders service with one deliberate bug.

``POST /orders`` with a negative ``quantity`` (for example ``-3``) reaches the
bulk-tier calculation, which raises ``ValueError`` and returns HTTP 500. The
fix is to reject non-positive quantities with HTTP 422 (see the marker below).
Replay wraps the app in the last line so such failures are captured (with
secrets redacted) in ``.replay/``.

``scripts/run_acceptance.py`` drives this app end to end and edits the marker
line to apply and revert the fix, so keep that line exactly as it is.
"""

import math

from fastapi import FastAPI, HTTPException  # noqa: F401  (used by scripts/run_acceptance.py)
from pydantic import BaseModel

from replay.sdk import instrument_fastapi

api = FastAPI(title="Orders")


class Order(BaseModel):
    item: str
    quantity: int
    total: float


@api.post("/orders")
async def create_order(order: Order):
    # REPLAY-FIX-POINT
    # BUG: a negative (or zero) quantity is not rejected. math.log2 raises
    # ValueError for it, which surfaces as HTTP 500.
    bulk_tier = int(math.log2(order.quantity))
    return {"unit_price": order.total / order.quantity, "bulk_tier": bulk_tier}


# instrument_fastapi returns the wrapped ASGI app, so serve `app`, not `api`.
app = instrument_fastapi(api)
