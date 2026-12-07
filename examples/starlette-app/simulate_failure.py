"""Send the failing request to the app in-process, no server needed.

Run it from this directory:  python simulate_failure.py
The request carries a fake bearer token, cookie and password so you can
check that none of them end up in the captured snapshot.
"""

import asyncio
import json

from app import app


async def post_failing_order() -> int:
    body = json.dumps({"item": "book", "quantity": 0, "total": 10, "password": "hunter2"}).encode()
    sent = []
    pending = [{"type": "http.request", "body": body, "more_body": False}]

    async def receive():
        return pending.pop(0) if pending else {"type": "http.disconnect"}

    async def send(message):
        sent.append(message)

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/orders",
        "raw_path": b"/orders",
        "query_string": b"token=not-a-real-token",
        "headers": [
            (b"host", b"shop.example"),
            (b"content-type", b"application/json"),
            (b"authorization", b"Bearer not-a-real-bearer-token"),
            (b"cookie", b"session=not-a-real-session"),
        ],
        "server": ("shop.example", 80),
        "client": ("127.0.0.1", 50000),
    }

    try:
        await app(scope, receive, send)
    except ZeroDivisionError:
        return 500  # the server would answer 500; Replay has captured it
    return next(m["status"] for m in sent if m["type"] == "http.response.start")


if __name__ == "__main__":
    print("HTTP status:", asyncio.run(post_failing_order()))
