"""Read-only, local Amazon Music companion (experimental).

The user signs in to the normal Amazon web page in a dedicated Chromium
profile. Playwright's browser context manages its own session. This program
never reads, exports, or logs cookies, passwords, OTPs, or browser storage.
It exposes six bounded metadata operations, no arbitrary requests or writes.
"""
from __future__ import annotations

import argparse
import asyncio
import importlib
import ipaddress
import os
import secrets
import ssl
import sys
import types
from pathlib import Path
from typing import Any

import aiohttp
from aiohttp import web
from multidict import CIMultiDict

# Load the shared pure Python transport without importing Home Assistant.
_pkg = types.ModuleType("amazon_music")
_pkg.__path__ = [str(Path(__file__).resolve().parents[1] / "custom_components" / "amazon_music")]
sys.modules.setdefault("amazon_music", _pkg)
api_module = importlib.import_module("amazon_music.api")
constants = importlib.import_module("amazon_music.const")
protocol = importlib.import_module("amazon_music.browser_bridge")

ALLOWED = {
    "get_track": "async_get_track",
    "list_playlists": "async_list_playlists",
    "list_followed_playlists": "async_list_followed_playlists",
    "get_playlist_tracks": "async_get_playlist_tracks",
    "search": "async_search",
    "search_catalog": "async_search_catalog",
}


class BrowserResponse:
    """Only keep HTTP status and parsed data; never expose response cookies."""

    def __init__(self, response):
        self._response = response
        self.status = response.status
        self.headers = CIMultiDict()

    async def json(self, **_kwargs):
        return await self._response.json()


class _BrowserRequest:
    def __init__(self, context, url, headers, data):
        self.context, self.url, self.headers, self.data = context, url, headers, data
        self.response = None

    async def __aenter__(self):
        try:
            self.response = await self.context.request.post(
                self.url, data=self.data, headers=self.headers,
                max_redirects=0, timeout=30_000, fail_on_status_code=False,
            )
        except Exception as err:
            # Browser exceptions sometimes contain request headers; never forward them.
            raise aiohttp.ClientConnectionError("browser request failed") from None
        return BrowserResponse(self.response)

    async def __aexit__(self, *_):
        if self.response is not None:
            await self.response.dispose()


class BrowserSession:
    """Transport for only the two existing Amazon Music metadata endpoints."""

    def __init__(self, context):
        self.context = context

    def post(self, url, *, headers, data, **_kwargs):
        if url not in (constants.CONFIG_URL, constants.GQL_URL):
            raise ValueError("Unapproved endpoint")
        # BrowserContext.request shares its own cookie jar with the context.
        # No Cookie value or Set-Cookie is read or copied into Python.
        safe_headers = {k: v for k, v in headers.items()
                        if k.lower() not in ("cookie", "authorization", "user-agent")}
        return _BrowserRequest(self.context, url, safe_headers, data)


def _string(value):
    return isinstance(value, str) and 0 < len(value) <= 512


def _limit(value, maximum=5000):
    return type(value) is int and 1 <= value <= maximum


def valid_args(operation, args):
    if not isinstance(args, list):
        return False
    if operation == "status":
        return args == []
    if operation in ("get_track", "search"):
        return len(args) == 1 and _string(args[0])
    if operation in ("list_playlists", "list_followed_playlists"):
        return len(args) == 1 and _limit(args[0])
    if operation == "get_playlist_tracks":
        return len(args) == 2 and _string(args[0]) and _limit(args[1])
    if operation == "search_catalog":
        return (len(args) == 3 and _string(args[0]) and _limit(args[2], 50)
                and (args[1] is None or (
                    isinstance(args[1], list) and 1 <= len(args[1]) <= 4
                    and all(isinstance(t, str) and t in constants.SEARCH_TYPES for t in args[1])
                )))
    return False


def create_app(client, token: str):
    """Expose authenticated bounded reads only. No cookie/credential endpoints."""
    if len(token) < 32:
        raise ValueError("Pairing token too short")
    gate = asyncio.Lock()

    def reply(status, error):
        return web.json_response({"protocol": protocol.PROTOCOL, "ok": False, "error": error}, status=status)

    async def operate(request):
        expected = "Bearer " + token
        if not secrets.compare_digest(request.headers.get("Authorization", "").encode(), expected.encode()):
            return reply(401, "pairing_required")
        try:
            body = await request.json()
        except (ValueError, web.HTTPException):
            return reply(400, "invalid_request")
        if not isinstance(body, dict) or body.get("protocol") != protocol.PROTOCOL:
            return reply(400, "invalid_protocol")
        operation, args, expected_account = (body.get(k) for k in ("operation", "args", "expected_account"))
        if not isinstance(operation, str) or operation not in ("status", *ALLOWED) or not valid_args(operation, args):
            return reply(403, "read_only_allowlist")
        if expected_account is not None and not _string(expected_account):
            return reply(400, "invalid_account")
        try:
            async with gate:
                # Bind every operation to the signed-in account; never change
                # accounts silently, even after a user signs in again.
                await client.async_refresh_config()
                account = client.customer_id
                if not account or (expected_account is not None and account != expected_account):
                    return reply(403, "wrong_account")
                result = None if operation == "status" else await getattr(client, ALLOWED[operation])(*args)
        except api_module.AmazonMusicAuthError:
            return reply(401, "amazon_signin_required")
        except Exception:
            return reply(503, "upstream_unavailable")
        return web.json_response({"protocol": protocol.PROTOCOL, "ok": True, "account": account, "result": result})

    app = web.Application(client_max_size=16_384)
    app.router.add_post("/v1/operation", operate)
    return app


def read_private_token(path: Path) -> str:
    if path.is_symlink() or not path.is_file():
        raise ValueError("Pairing token must be a regular private file")
    if os.name == "posix" and path.stat().st_mode & 0o077:
        raise ValueError("Pairing token file permissions must be 0600")
    token = path.read_text(encoding="utf-8").strip()
    if len(token) < 32 or any(ord(c) < 33 or ord(c) > 126 for c in token):
        raise ValueError("Invalid pairing token")
    return token


def validate_bind(host: str) -> str:
    address = ipaddress.ip_address(host)
    if address.is_unspecified or address.is_multicast or not (address.is_loopback or address.is_private):
        raise ValueError('Only a specific local or private IP is permitted')
    return host


async def run(args):
    # Import only at runtime so offline tests never launch a real browser.
    from playwright.async_api import async_playwright

    validate_bind(args.host)
    token = read_private_token(args.token_file)
    profile = args.profile.expanduser().resolve()
    repo = Path(__file__).resolve().parents[1]
    if profile == repo or repo in profile.parents:
        raise ValueError("Keep the dedicated profile outside the repository")
    profile.mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.name == "posix" and profile.stat().st_mode & 0o077:
        raise ValueError("Browser profile must be private (chmod 700)")
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.minimum_version = ssl.TLSVersion.TLSv1_2
    tls.load_cert_chain(args.tls_cert, args.tls_key)

    async with async_playwright() as pw:
        browser = await pw.chromium.launch_persistent_context(
            str(profile), headless=args.headless,
            accept_downloads=False, chromium_sandbox=True,
            executable_path=args.browser_executable,
        )
        try:
            if not args.headless:
                page = browser.pages[0] if browser.pages else await browser.new_page()
                await page.goto(constants.WEB_URL)
                print("Connectez-vous directement sur la page Amazon si nécessaire. Aucun mot de passe n'est demandé par le compagnon.")
            client = api_module.AmazonMusicApi(BrowserSession(browser), "")
            runner = web.AppRunner(create_app(client, token), access_log=None)
            await runner.setup()
            try:
                site = web.TCPSite(runner, host=args.host, port=args.port, ssl_context=tls)
                await site.start()
                print(f"Compagnon de lecture prêt sur {args.host}:{args.port} (HTTPS).")
                await asyncio.Event().wait()
            finally:
                await runner.cleanup()
        finally:
            await browser.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", type=Path, required=True)
    parser.add_argument("--token-file", type=Path, required=True)
    parser.add_argument("--tls-cert", type=Path, required=True)
    parser.add_argument("--tls-key", type=Path, required=True)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8643)
    parser.add_argument("--headless", action="store_true")
    parser.add_argument("--browser-executable", default=None, help="Optional trusted system Chromium")
    args = parser.parse_args()
    try:
        asyncio.run(run(args))
    except KeyboardInterrupt:
        pass
    except Exception:
        # Never show raw Playwright exception contents or secret paths.
        print("Démarrage impossible : vérifier navigateur, profil privé, certificat, port et jeton.", file=sys.stderr)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
