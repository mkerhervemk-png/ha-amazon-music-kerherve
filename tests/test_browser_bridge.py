"""Experimental bridge verification with synthetic responses; no Amazon access."""
import importlib
import sys
import types
import unittest
from pathlib import Path

from aiohttp.test_utils import TestClient, TestServer

pkg = types.ModuleType("amazon_music")
pkg.__path__ = [str(Path(__file__).resolve().parents[1] / "custom_components" / "amazon_music")]
sys.modules.setdefault("amazon_music", pkg)
bridge = importlib.import_module("amazon_music.browser_bridge")
api = importlib.import_module("amazon_music.api")
companion = importlib.import_module("experiments.browser_companion")

TOKEN = "test-pairing-not-a-credential-" + "x" * 24
PIN = "ab" * 32


class FakeAmazon:
    customer_id = "fake-customer"

    def __init__(self):
        self.calls = []
        self.failure = None

    async def async_refresh_config(self):
        if self.failure:
            raise self.failure
        return {"customerId": self.customer_id, "csrf": {"token": "private-test-value"}}

    async def async_list_playlists(self, limit):
        self.calls.append(("list", limit))
        return [{"id": "test", "title": "Synthetic playlist"}]


class ServerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.amazon = FakeAmazon()
        self.http = TestClient(TestServer(companion.create_app(self.amazon, TOKEN)))
        await self.http.start_server()

    async def asyncTearDown(self):
        await self.http.close()

    async def request(self, operation, args, *, token=TOKEN, account=None):
        return await self.http.post("/v1/operation",
            headers={"Authorization": "Bearer " + token},
            json={"protocol": 1, "operation": operation, "args": args,
                  "expected_account": account})

    async def test_authenticated_read(self):
        r = await self.request("list_playlists", [4], account="fake-customer")
        self.assertEqual(r.status, 200)
        result = await r.json()
        self.assertEqual(result["result"][0]["id"], "test")
        self.assertEqual(self.amazon.calls, [("list", 4)])
        self.assertNotIn("private-test-value", str(result))

    async def test_status_does_not_export_session(self):
        r = await self.request("status", [])
        body = await r.json()
        self.assertEqual(body, {"protocol": 1, "ok": True, "account": "fake-customer", "result": None})

    async def test_unpaired_client(self):
        r = await self.request("list_playlists", [1], token="wrong")
        self.assertEqual(r.status, 401)
        self.assertEqual(self.amazon.calls, [])

    async def test_write_and_arbitrary_operations_rejected(self):
        for op in ("delete_playlist", "create_playlist", "set_track_like", "async_refresh_config", "post", "get_cookies"):
            r = await self.request(op, [])
            self.assertEqual(r.status, 403, op)
        self.assertEqual(self.amazon.calls, [])

    async def test_invalid_args_and_size_rejected(self):
        for args in ([0], [True], [5001], ["500"], [], [1, 2]):
            r = await self.request("list_playlists", args)
            self.assertEqual(r.status, 403, args)

    async def test_wrong_account_rejected(self):
        r = await self.request("list_playlists", [1], account="other")
        self.assertEqual(r.status, 403)
        self.assertEqual(self.amazon.calls, [])

    async def test_expired_session(self):
        self.amazon.failure = api.AmazonMusicAuthError("secret-test-error")
        r = await self.request("status", [])
        self.assertEqual(r.status, 401)
        self.assertNotIn("secret-test-error", await r.text())

    async def test_upstream_error_redacted(self):
        self.amazon.failure = RuntimeError("secret-test-error")
        r = await self.request("status", [])
        self.assertEqual(r.status, 503)
        self.assertNotIn("secret-test-error", await r.text())


class FakeResponse:
    status = 200
    async def json(self, **kwargs):
        return {"protocol": 1, "ok": True, "account": "fake-customer", "result": []}
    async def __aenter__(self):
        return self
    async def __aexit__(self, *_):
        pass


class FakeSession:
    def __init__(self):
        self.calls = []
    def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return FakeResponse()


class ClientTests(unittest.IsolatedAsyncioTestCase):
    async def test_pinned_https_and_identity(self):
        session = FakeSession()
        client = bridge.BrowserBridgeClient(session, "https://127.0.0.1:8643", TOKEN, PIN)
        await client.async_refresh_config()
        await client.async_list_playlists(1)
        self.assertEqual(client.customer_id, "fake-customer")
        _, fields = session.calls[-1]
        self.assertEqual(fields["ssl"].fingerprint, bytes.fromhex(PIN))
        self.assertEqual(fields["json"]["expected_account"], "fake-customer")
        self.assertFalse(fields["allow_redirects"])

    async def test_wrong_account_on_client(self):
        session = FakeSession()
        client = bridge.BrowserBridgeClient(session, "https://127.0.0.1:8643", TOKEN, PIN, expected_customer_id="other")
        with self.assertRaises(api.AmazonMusicAuthError):
            await client.async_refresh_config()

    async def test_write_never_contacts_companion(self):
        session = FakeSession()
        client = bridge.BrowserBridgeClient(session, "https://127.0.0.1:8643", TOKEN, PIN)
        for method in (client.async_create_playlist, client.async_delete_playlist,
                       client.async_add_track, client.async_remove_track, client.async_set_track_like):
            with self.assertRaises(api.AmazonMusicError):
                await method("synthetic")
        self.assertEqual(session.calls, [])

    def test_https_pin_and_pairing_validation(self):
        for url in ("http://127.0.0.1", "https://a:b@host", "https://host/path",
                    "https://host?key=value", "https://host#fragment"):
            with self.assertRaises(ValueError):
                bridge.validate_bridge_config(url, TOKEN, PIN)
        for token, pin in (("short", PIN), (TOKEN, "aa"), (TOKEN, "nothex"), ("x" * 32 + "\n", PIN)):
            with self.assertRaises(ValueError):
                bridge.validate_bridge_config("https://127.0.0.1", token, pin)

    def test_specific_local_bind_only(self):
        for host in ("0.0.0.0", "::", "8.8.8.8", "224.1.1.1"):
            with self.assertRaises(ValueError):
                companion.validate_bind(host)
        self.assertEqual(companion.validate_bind("127.0.0.1"), "127.0.0.1")

    def test_transport_does_not_handle_browser_cookies(self):
        session = companion.BrowserSession(object())
        request = session.post(companion.constants.CONFIG_URL,
            headers={"cookie": "private-test-cookie", "Authorization": "private", "accept": "application/json"},
            data="{}")
        self.assertEqual(request.headers, {"accept": "application/json"})
        with self.assertRaises(ValueError):
            session.post("https://unrelated.invalid", headers={}, data="{}")


class TLSPairingTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_https_pinned_certificate_and_rejection(self):
        import hashlib
        import ssl
        import subprocess
        import tempfile
        import aiohttp

        with tempfile.TemporaryDirectory() as d:
            cert, key = Path(d) / "cert.pem", Path(d) / "key.pem"
            # A throwaway local test identity only. No Amazon or user credentials.
            subprocess.run(
                ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                 "-days", "1", "-subj", "/CN=synthetic-local",
                 "-keyout", str(key), "-out", str(cert)],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True,
            )
            pin = hashlib.sha256(ssl.PEM_cert_to_DER_cert(cert.read_text())).hexdigest()
            tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            tls.load_cert_chain(cert, key)
            server = TestServer(companion.create_app(FakeAmazon(), TOKEN), scheme="https")
            await server.start_server(ssl=tls)
            try:
                async with aiohttp.ClientSession() as session:
                    origin = str(server.make_url("/")).rstrip("/")
                    client = bridge.BrowserBridgeClient(session, origin, TOKEN, pin)
                    await client.async_refresh_config()
                    self.assertEqual(client.customer_id, "fake-customer")
                    self.assertEqual((await client.async_list_playlists(1))[0]["id"], "test")
                    counterfeit = bridge.BrowserBridgeClient(session, origin, TOKEN, "00" * 32)
                    with self.assertRaises(api.AmazonMusicError):
                        await counterfeit.async_refresh_config()
            finally:
                await server.close()
