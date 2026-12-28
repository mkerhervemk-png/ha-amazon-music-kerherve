"""Optional real Chromium smoke test using only a synthetic loopback site.

No production account, network service, real credential or third-party site.
"""
from __future__ import annotations

import asyncio
import os
import shutil
import tempfile

from aiohttp import web
from playwright.async_api import async_playwright


async def main():
    chromium = shutil.which("chromium") or shutil.which("google-chrome")
    app = web.Application()

    async def sign_in(_):
        response = web.Response(text="Synthetic local sign-in")
        response.set_cookie("test_session", "synthetic-only", max_age=3600, httponly=True)
        return response

    async def status(request):
        return web.json_response({"signed_in": request.cookies.get("test_session") == "synthetic-only"})

    app.router.add_get("/signin", sign_in)
    app.router.add_get("/status", status)
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = runner.addresses[0][1]
    origin = f"http://127.0.0.1:{port}"
    try:
        with tempfile.TemporaryDirectory() as profile:
            async with async_playwright() as pw:
                options = {"headless": True}
                if chromium and not os.path.isfile(pw.chromium.executable_path):
                    options["executable_path"] = chromium
                for run in (1, 2):
                    context = await pw.chromium.launch_persistent_context(profile, **options)
                    try:
                        if run == 1:
                            page = context.pages[0] if context.pages else await context.new_page()
                            await page.goto(origin + "/signin")
                        # Shared browser context sends its own session. The test
                        # never exports or enumerates the cookie store.
                        response = await context.request.get(origin + "/status")
                        assert (await response.json())["signed_in"] is True
                        await response.dispose()
                    finally:
                        await context.close()
                print("PASS: synthetic login survived a real Chromium restart; no cookie export.")
    finally:
        await runner.cleanup()


if __name__ == "__main__":
    asyncio.run(main())
