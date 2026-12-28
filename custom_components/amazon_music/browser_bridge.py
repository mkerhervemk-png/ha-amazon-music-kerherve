"""Experimental, read-only client for a separately deployed browser bridge.

No Amazon password or cookie ever crosses this interface. The local companion
must be pinned to a trusted TLS certificate and authenticated with its own token.
"""
from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

import aiohttp

from .api import AmazonMusicAuthError, AmazonMusicError

CONF_AUTH_MODE = "auth_mode"
CONF_BRIDGE_URL = "bridge_url"
CONF_BRIDGE_TOKEN = "bridge_token"
CONF_BRIDGE_FINGERPRINT = "bridge_fingerprint"
MODE_COOKIES = "cookies"
MODE_BROWSER = "browser"
PROTOCOL = 1

READ_OPERATIONS = frozenset({
    "get_track", "list_playlists", "list_followed_playlists",
    "get_playlist_tracks", "search", "search_catalog",
})


def validate_bridge_config(url: str, token: str, fingerprint: str) -> tuple[str, bytes]:
    """Reject insecure endpoints and weak/malformed pairing credentials."""
    parts = urlsplit(url.strip())
    if (parts.scheme != "https" or not parts.hostname or parts.username is not None
            or parts.password is not None or parts.query or parts.fragment
            or parts.path not in ("", "/")):
        raise ValueError("An HTTPS origin is required")
    # Read port so an invalid port cannot slip through.
    _ = parts.port
    if len(token) < 32 or token.strip() != token or any(ord(c) < 33 or ord(c) > 126 for c in token):
        raise ValueError("Invalid pairing token")
    pin = bytes.fromhex(fingerprint)
    if len(pin) != 32:
        raise ValueError("A SHA-256 certificate fingerprint is required")
    return url.strip().rstrip("/"), pin


class BrowserBridgeClient:
    """Same read-only interface as the existing client; writes fail closed."""

    def __init__(
        self, session: aiohttp.ClientSession, url: str, token: str,
        fingerprint: str, *, expected_customer_id: str | None = None,
    ):
        self._url, pin = validate_bridge_config(url, token, fingerprint)
        self._pin = aiohttp.Fingerprint(pin)
        self._session = session
        self._token = token
        self._expected_customer_id = expected_customer_id
        self._customer_id = None

    @property
    def customer_id(self) -> str | None:
        return self._customer_id

    async def _call(self, operation: str, args: list[Any]) -> Any:
        if operation != "status" and operation not in READ_OPERATIONS:
            raise AmazonMusicError("Mode navigateur expérimental : écriture refusée")
        try:
            async with self._session.post(
                self._url + "/v1/operation",
                headers={"Authorization": "Bearer " + self._token},
                json={"protocol": PROTOCOL, "operation": operation, "args": args,
                      "expected_account": self._expected_customer_id},
                ssl=self._pin, allow_redirects=False,
                timeout=aiohttp.ClientTimeout(total=90),
            ) as response:
                if response.status in (401, 403):
                    raise AmazonMusicAuthError("Reconnexion ou appairage du navigateur requis")
                if response.status != 200:
                    raise AmazonMusicError(f"Passerelle navigateur : HTTP {response.status}")
                body = await response.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError, ValueError) as err:
            raise AmazonMusicError("Passerelle navigateur inaccessible ou réponse invalide") from err
        if not isinstance(body, dict) or body.get("protocol") != PROTOCOL or body.get("ok") is not True:
            raise AmazonMusicError("Réponse incompatible de la passerelle")
        customer = body.get("account")
        if not isinstance(customer, str) or not customer:
            raise AmazonMusicError("Compte de la passerelle non identifié")
        if self._expected_customer_id and customer != self._expected_customer_id:
            raise AmazonMusicAuthError("Compte Amazon Music différent")
        self._customer_id = self._expected_customer_id = customer
        return body.get("result")

    async def async_refresh_config(self) -> dict[str, Any]:
        await self._call("status", [])
        return {"customerId": self.customer_id}

    async def async_keepalive(self) -> None:
        await self.async_refresh_config()

    async def async_get_track(self, track_id):
        return await self._call("get_track", [track_id])

    async def async_list_playlists(self, limit=500):
        return await self._call("list_playlists", [limit])

    async def async_list_followed_playlists(self, limit=500):
        return await self._call("list_followed_playlists", [limit])

    async def async_get_playlist_tracks(self, playlist_id, limit=100):
        return await self._call("get_playlist_tracks", [playlist_id, limit])

    async def async_search(self, query):
        return await self._call("search", [query])

    async def async_search_catalog(self, query, types=None, limit=10):
        return await self._call("search_catalog", [query, types, limit])

    async def _deny_write(self, *_args, **_kwargs):
        raise AmazonMusicError("Mode navigateur expérimental : écriture refusée")

    # The existing Home Assistant service names remain registered, but the
    # experimental transport must not create another path around Guardian.
    async_create_playlist = _deny_write
    async_delete_playlist = _deny_write
    async_add_track = _deny_write
    async_remove_track = _deny_write
    async_set_track_like = _deny_write
