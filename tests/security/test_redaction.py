"""Redaction: secrets must never reach disk, through any capture path."""

from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest

import asgi_helpers as h
from replay.capture.middleware import ReplayCaptureMiddleware
from replay.config.models import PrivacyConfig
from replay.integrations import instrument_asgi
from replay.privacy.redactor import Redactor

# ---- the Redactor itself ---------------------------------------------------


def test_headers_dict_in_dict_out_and_pairs_in_pairs_out():
    redactor = Redactor()
    as_dict = redactor.headers({"Authorization": "Bearer x", "accept": "*/*"})
    assert as_dict == {"Authorization": "[REDACTED]", "accept": "*/*"}

    as_pairs = redactor.headers([("Authorization", "Bearer x"), ("accept", "*/*")])
    assert as_pairs == (("Authorization", "[REDACTED]"), ("accept", "*/*"))


@pytest.mark.parametrize(
    "name",
    [
        "authorization",
        "Authorization",
        "AUTHORIZATION",
        "X-API-Key",
        "proxy-authorization",
        "Cookie",
        "Set-Cookie",
    ],
)
def test_sensitive_headers_are_redacted_case_insensitively(name):
    assert Redactor().headers({name: "topsecret"})[name] == "[REDACTED]"


def test_cookies_are_fully_redacted_by_default_and_keep_names_when_not():
    assert Redactor().headers({"cookie": "a=1; b=2"})["cookie"] == "[REDACTED]"

    # With "cookie" also listed in redact_headers (the default), the whole
    # header stays redacted even if redact_all_cookies is off: fail-closed.
    default_list = Redactor(PrivacyConfig(redact_all_cookies=False))
    assert default_list.headers({"cookie": "sid=abc"})["cookie"] == "[REDACTED]"

    relaxed = Redactor(PrivacyConfig(redact_all_cookies=False, redact_headers=("authorization",)))
    value = relaxed.headers({"cookie": "sid=abc; theme=dark"})["cookie"]
    assert "abc" not in value and "dark" not in value
    assert "sid=" in value and "theme=" in value


def test_query_redaction_by_name_not_value():
    out = Redactor().query("token=abc&page=1&Access_Token=zzz&q=hello")
    assert "abc" not in out and "zzz" not in out
    assert "page=1" in out and "q=hello" in out


def test_query_redaction_handles_encoded_names_and_repeats():
    out = Redactor().query("to%6Ben=abc&token=def&token=ghi")
    for secret in ("abc", "def", "ghi"):
        assert secret not in out


@pytest.mark.parametrize(
    "key",
    [
        "password",
        "Password",
        "user_password",
        "api-key",
        "apiKey_token",
        "client_secret",
        "refresh_token",
        "credit_card",
    ],
)
def test_body_fields_redacted_at_any_depth(key):
    body = {"a": {"b": [{"c": {key: "TOPSECRET"}}]}, "ok": "visible"}
    out = json.dumps(Redactor().body(body))
    assert "TOPSECRET" not in out and "visible" in out


def test_text_secrets_are_redacted():
    redactor = Redactor()
    assert "abc123" not in redactor.secrets("Authorization: Bearer abc123")
    assert "hunter2" not in redactor.secrets("login failed password=hunter2, retry")
    assert "keep me" in redactor.secrets("keep me")


def test_custom_replacement_and_extra_fields():
    config = PrivacyConfig(redact_replacement="<hidden>", redact_body_fields=("ssn_x",))
    redactor = Redactor(config)
    assert redactor.body({"ssn_x": "1", "n": 2}) == {"ssn_x": "<hidden>", "n": 2}
    assert redactor.headers({"authorization": "x"})["authorization"] == "<hidden>"


# ---- the whole capture pipeline ---------------------------------------------


def _stored_text(config) -> str:
    return "\n".join(p.read_text() for p in Path(config.storage.directory).glob("snapshots/*.json"))


def test_no_planted_secret_reaches_disk_through_real_pipeline(tmp_path):
    config = h.make_config(tmp_path)
    project = tmp_path / "p"
    h.write_project(project)
    h.capture_failure(project, config)

    text = _stored_text(config)
    assert text
    for secret in h.ALL_SECRETS:
        assert secret not in text, f"{secret!r} was stored"


def test_secret_in_exception_message_is_redacted(tmp_path):
    config = h.make_config(tmp_path)

    async def app(scope, receive, send):
        raise RuntimeError("db login failed password=SUPERSECRETPW for user")

    wrapped = instrument_asgi(app, config=config)
    _, _, error = h.call_app(wrapped, "GET", "/boom")
    assert isinstance(error, RuntimeError), "the app's own error must surface"
    assert "SUPERSECRETPW" not in _stored_text(config)


def test_secret_in_response_body_and_headers_is_redacted(tmp_path):
    config = h.make_config(tmp_path)

    async def app(scope, receive, send):
        await receive()
        await send(
            {
                "type": "http.response.start",
                "status": 500,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"set-cookie", b"session=RESPONSE-COOKIE-SECRET"),
                ],
            }
        )
        await send(
            {
                "type": "http.response.body",
                "body": b'{"error": "x", "access_token": "RESPONSE-TOKEN-SECRET"}',
            }
        )

    wrapped = instrument_asgi(app, config=config)
    status, _, _ = h.call_app(wrapped, "GET", "/x")
    assert status == 500
    text = _stored_text(config)
    assert "RESPONSE-COOKIE-SECRET" not in text
    assert "RESPONSE-TOKEN-SECRET" not in text


def test_secrets_in_text_request_body_are_redacted(tmp_path):
    config = h.make_config(tmp_path)

    async def app(scope, receive, send):
        await receive()
        raise RuntimeError("boom")

    wrapped = instrument_asgi(app, config=config)
    h.call_app(
        wrapped,
        "POST",
        "/x",
        headers=[("content-type", "text/plain")],
        body=b"user=bob&password=TEXTBODYSECRET&x=1",
    )
    assert "TEXTBODYSECRET" not in _stored_text(config)


def test_capture_failures_never_replace_the_apps_own_exception(tmp_path, caplog):
    """A bug in capture code must not hide or change the app's error."""

    class ExplodingRedactor:
        def headers(self, headers):
            raise ValueError("redactor bug")

        def query(self, q):
            raise ValueError("redactor bug")

        def body(self, b):
            raise ValueError("redactor bug")

        def secrets(self, t):
            raise ValueError("redactor bug")

    class AppError(Exception):
        pass

    async def app(scope, receive, send):
        raise AppError("the real problem")

    recorded = []
    middleware = ReplayCaptureMiddleware(app, recorded.append, redactor=ExplodingRedactor())
    with caplog.at_level(logging.ERROR):
        _, _, error = h.call_app(middleware, "GET", "/")

    assert isinstance(error, AppError), f"got {error!r} instead of the app's error"
    assert recorded == [], "nothing may be stored when redaction fails"


def test_failed_redaction_stores_nothing_for_error_responses(tmp_path):
    class ExplodingRedactor:
        def headers(self, headers):
            raise ValueError("redactor bug")

        def query(self, q):
            raise ValueError("redactor bug")

        def body(self, b):
            raise ValueError("redactor bug")

        def secrets(self, t):
            raise ValueError("redactor bug")

    async def app(scope, receive, send):
        await receive()
        await send({"type": "http.response.start", "status": 500, "headers": []})
        await send({"type": "http.response.body", "body": b"oops"})

    recorded = []
    middleware = ReplayCaptureMiddleware(app, recorded.append, redactor=ExplodingRedactor())
    status, body, error = h.call_app(middleware, "GET", "/")
    assert (status, body, error) == (500, b"oops", None)
    assert recorded == []


def test_headers_with_credential_words_in_their_name_are_redacted():
    from replay.privacy.redactor import Redactor

    redacted = Redactor().headers(
        {"X-Auth-Token": "t1", "x-client-secret": "t2", "X-Custom": "keep"}
    )

    assert redacted["X-Auth-Token"] == "[REDACTED]"
    assert redacted["x-client-secret"] == "[REDACTED]"
    assert redacted["X-Custom"] == "keep"
