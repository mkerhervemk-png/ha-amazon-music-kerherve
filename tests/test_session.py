"""Offline regression tests; never contact Amazon or use real session credentials."""
import asyncio
import importlib
import json
import sys
import types
import unittest
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from pathlib import Path

from multidict import CIMultiDict

# Load the transport independently of Home Assistant's runtime.
pkg = types.ModuleType("amazon_music")
pkg.__path__ = [str(Path(__file__).resolve().parents[1] / "custom_components" / "amazon_music")]
sys.modules.setdefault("amazon_music", pkg)
api = importlib.import_module("amazon_music.api")
const = importlib.import_module("amazon_music.const")
persistence = importlib.import_module("amazon_music.session_state")

CONFIG = {"customerId": "fake-account", "csrf": {"token": "fake", "rnd": "r", "ts": "1"}}


class Response:
    def __init__(self, status=200, payload=None, cookies=(), error=None):
        self.status = status
        self.payload = payload
        self.headers = CIMultiDict(("Set-Cookie", item) for item in cookies)
        self.error = error

    async def json(self, **kwargs):
        if self.error:
            raise self.error
        return self.payload


class Request:
    def __init__(self, owner, response):
        self.owner = owner
        self.response = response

    async def __aenter__(self):
        self.owner.active += 1
        self.owner.maximum = max(self.owner.active, self.owner.maximum)
        await asyncio.sleep(.001)
        return self.response

    async def __aexit__(self, *_):
        self.owner.active -= 1


class FakeSession:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.requests = []
        self.active = self.maximum = 0

    def post(self, url, **kwargs):
        self.requests.append((url, kwargs))
        if not self.responses:
            raise AssertionError("Unexpected additional request")
        response = self.responses.pop(0)
        if isinstance(response, BaseException):
            raise response
        return Request(self, response)


def cookie(response_id):
    return [f"session-token=fake-{response_id}; Path=/; Secure"]


class SessionTests(unittest.IsolatedAsyncioTestCase):
    async def test_parallel_requests_keep_latest_cookie(self):
        session = FakeSession(
            Response(payload=CONFIG, cookies=cookie("1")),
            Response(payload={"data": {"a": 1}}, cookies=cookie("2")),
            Response(payload=CONFIG, cookies=cookie("3")),
            Response(payload={"data": {"a": 2}}, cookies=cookie("4")),
        )
        saved = []
        client = api.AmazonMusicApi(session, "session-token=fake-0", saved.append)
        await client.async_refresh_config()
        await asyncio.gather(
            client._gql("Track", const.QUERY_TRACK, {"id": "test"}),
            client.async_keepalive(),
            client._gql("Track", const.QUERY_TRACK, {"id": "test"}),
        )
        self.assertEqual(session.maximum, 1)
        self.assertEqual(
            [x[1]["headers"]["cookie"] for x in session.requests],
            [f"session-token=fake-{i}" for i in range(4)],
        )
        self.assertEqual(saved, [f"session-token=fake-{i}" for i in range(1, 5)])
        self.assertTrue(all(not request[1]["allow_redirects"] for request in session.requests))

    async def test_read_only_refreshes_once_on_auth_error(self):
        session = FakeSession(
            Response(payload=CONFIG),
            Response(403),
            Response(payload=CONFIG, cookies=cookie("1")),
            Response(payload={"data": {"track": {}}}),
        )
        client = api.AmazonMusicApi(session, "session-token=fake-0")
        self.assertEqual(await client._gql("Track", const.QUERY_TRACK, {}), {"track": {}})
        self.assertEqual(len(session.requests), 4)
        self.assertEqual(session.requests[3][1]["headers"]["cookie"], "session-token=fake-1")

    async def test_read_auth_failure_is_not_retried_forever(self):
        session = FakeSession(Response(payload=CONFIG), Response(401), Response(payload=CONFIG), Response(401))
        client = api.AmazonMusicApi(session, "session-token=fake")
        with self.assertRaises(api.AmazonMusicAuthError):
            await client._gql("Track", const.QUERY_TRACK, {})
        self.assertEqual(len(session.requests), 4)

    async def test_write_never_replayed_after_401(self):
        session = FakeSession(Response(payload=CONFIG), Response(401))
        client = api.AmazonMusicApi(session, "session-token=fake")
        with self.assertRaises(api.AmazonMusicAuthError):
            await client._gql("create", const.MUTATION_CREATE_PLAYLIST, {})
        self.assertEqual(len(session.requests), 2)

    async def test_timeout_does_not_invalidate_auth_or_hold_lock(self):
        session = FakeSession(
            Response(payload=CONFIG),
            TimeoutError("do not expose content"),
            Response(payload={"data": {"ok": 1}}),
        )
        client = api.AmazonMusicApi(session, "session-token=fake")
        with self.assertRaises(api.AmazonMusicError) as err:
            await client._gql("Track", const.QUERY_TRACK, {})
        self.assertNotIsInstance(err.exception, api.AmazonMusicAuthError)
        self.assertNotIn("do not expose", str(err.exception))
        self.assertEqual(await client._gql("Track", const.QUERY_TRACK, {}), {"ok": 1})

    async def test_redirect_is_not_followed(self):
        session = FakeSession(Response(302))
        client = api.AmazonMusicApi(session, "session-token=fake")
        with self.assertRaises(api.AmazonMusicAuthError):
            await client.async_refresh_config()
        self.assertEqual(len(session.requests), 1)
        self.assertFalse(session.requests[0][1]["allow_redirects"])

    async def test_wrong_account_does_not_persist_cookies(self):
        session = FakeSession(Response(payload={**CONFIG, "customerId": "other"}, cookies=cookie("wrong")))
        saved = []
        client = api.AmazonMusicApi(session, "session-token=fake", saved.append, expected_customer_id="fake-account")
        with self.assertRaises(api.AmazonMusicAuthError):
            await client.async_refresh_config()
        self.assertEqual(saved, [])
        self.assertEqual(client.cookies, "session-token=fake")

    async def test_second_refresh_checks_original_identity(self):
        session = FakeSession(Response(payload=CONFIG), Response(payload={**CONFIG, "customerId": "other"}))
        client = api.AmazonMusicApi(session, "session-token=fake")
        await client.async_refresh_config()
        with self.assertRaises(api.AmazonMusicAuthError):
            await client.async_keepalive()

    async def test_explicit_cookie_revocation_is_respected(self):
        session = FakeSession(Response(401, cookies=["session-token=; Max-Age=0; Path=/"]))
        saved = []
        client = api.AmazonMusicApi(session, "session-token=fake; preference=ok", saved.append)
        with self.assertRaises(api.AmazonMusicAuthError):
            await client.async_refresh_config()
        self.assertEqual(client.cookies, "preference=ok")
        self.assertEqual(saved, ["preference=ok"])

    async def test_invalid_json_does_not_leak_body(self):
        session = FakeSession(Response(payload=CONFIG), Response(error=ValueError("private")))
        client = api.AmazonMusicApi(session, "session-token=fake")
        with self.assertRaises(api.AmazonMusicError) as err:
            await client._gql("Track", const.QUERY_TRACK, {})
        self.assertNotIn("private", str(err.exception))

    async def test_graphql_error_does_not_leak_body(self):
        session = FakeSession(Response(payload=CONFIG), Response(payload={"errors": [{"message": "secret-value"}]}))
        client = api.AmazonMusicApi(session, "session-token=fake")
        with self.assertRaises(api.AmazonMusicError) as err:
            await client._gql("Track", const.QUERY_TRACK, {})
        self.assertNotIn("secret-value", str(err.exception))

    async def test_http_429_is_not_retried(self):
        session = FakeSession(Response(payload=CONFIG), Response(429))
        client = api.AmazonMusicApi(session, "session-token=fake")
        with self.assertRaises(api.AmazonMusicError) as err:
            await client._gql("Track", const.QUERY_TRACK, {})
        self.assertNotIsInstance(err.exception, api.AmazonMusicAuthError)
        self.assertEqual(len(session.requests), 2)


class CookieTests(unittest.TestCase):
    def test_expiry_and_max_age_precedence(self):
        past = format_datetime(datetime.now(timezone.utc) - timedelta(days=1), usegmt=True)
        response = Response(cookies=[
            f"x=old; Expires={past}",
            f"y=new; Expires={past}; Max-Age=900",
            "z=old; Max-Age=-7",
        ])
        self.assertEqual(api._set_cookie_updates(response), {"x": None, "y": "new", "z": None})

    def test_old_client_cannot_replace_new_session(self):
        current = ["fake-old"]
        changes = []
        def write(value):
            current[0] = value
            changes.append(value)
        update = persistence.SessionPersistence(current[0], lambda: current[0], write)
        update("fake-rotated")
        update("fake-rotated")
        current[0] = "fake-new-login"
        update("fake-stale")
        self.assertEqual(current, ["fake-new-login"])
        self.assertEqual(changes, ["fake-rotated"])


if __name__ == "__main__":
    unittest.main()
