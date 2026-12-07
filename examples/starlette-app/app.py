"""A small Starlette orders service with one deliberate bug.

POST /orders with ``"quantity": 0`` divides by zero and returns HTTP 500.
Replay is switched on in the last two lines: they wrap the app so that
failures like that one are captured (with secrets redacted) in ``.replay/``.
"""

from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route

from replay.sdk import instrument_starlette


async def create_order(request):
    payload = await request.json()
    # BUG: a quantity of 0 raises ZeroDivisionError -> HTTP 500.
    unit_price = payload["total"] / payload["quantity"]
    return JSONResponse({"unit_price": unit_price})


app = Starlette(routes=[Route("/orders", create_order, methods=["POST"])])
app = instrument_starlette(app)
