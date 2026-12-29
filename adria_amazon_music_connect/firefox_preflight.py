"""Alternative engine check on local synthetic data. Never touches Amazon."""
from __future__ import annotations

import argparse
import asyncio
import os
import re
import tempfile

from aiohttp import web

from .diagnostics import report_failure


def sandbox_flags(text: str) -> bool:
    normalized = " ".join(text.lower().split())
    configured = re.search(r"(?<!effective )content process sandbox level\s+(\d+)", normalized)
    effective = re.search(r"effective content process sandbox level\s+(\d+)", normalized)
    return bool("seccomp-bpf (system call filtering) true" in normalized
                and "content process sandboxing true" in normalized
                and configured and effective and int(configured.group(1)) >= 5
                and int(effective.group(1)) >= int(configured.group(1)))


async def probe(*, diagnostics: bool = False) -> str:
    if os.name != "posix" or os.geteuid() == 0:
        return "UNPRIVILEGED_USER_REQUIRED"
    # Never accept an externally supplied flag intended to weaken Firefox sandbox.
    if any(name.startswith("MOZ_DISABLE_") and "SANDBOX" in name for name in os.environ):
        return "SANDBOX_OVERRIDE_REFUSED"
    async def sign_in(_request):
        response = web.Response(text="Synthetic local login — not Amazon")
        response.set_cookie("test_session", "synthetic-only", httponly=True, max_age=3600)
        return response

    async def status(request):
        return web.json_response({"signed_in": request.cookies.get("test_session") == "synthetic-only"})

    app = web.Application()
    app.router.add_get("/signin", sign_in)
    app.router.add_get("/status", status)
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    stage = "loopback"
    try:
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        origin = f"http://127.0.0.1:{runner.addresses[0][1]}"
        with tempfile.TemporaryDirectory(prefix="adria-firefox-probe-") as directory:
            stage = "driver"
            from playwright.async_api import async_playwright

            async with async_playwright() as pw:
                for run in (1, 2):
                    stage = f"launch_{run}"
                    try:
                        context = await pw.firefox.launch_persistent_context(
                            directory, headless=True, accept_downloads=False, timeout=30_000,
                            # Start content processes on demand within the existing task quota.
                            firefox_user_prefs={"dom.ipc.processPrelaunch.enabled": False},
                        )
                    except Exception as error:
                        if diagnostics:
                            report_failure("firefox", stage, error)
                        return "FIREFOX_LAUNCH_FAILED"
                    try:
                        stage = f"sandbox_report_{run}"
                        page = context.pages[0] if context.pages else await context.new_page()
                        await page.goto("about:support", timeout=15_000)
                        await page.get_by_text("Effective Content Process Sandbox Level", exact=True).wait_for(timeout=15_000)
                        report = await page.locator("body").inner_text(timeout=10_000)
                        if not sandbox_flags(report):
                            return "FIREFOX_DEFAULT_SANDBOX_NOT_CONFIRMED"
                        stage = f"browser_session_{run}"
                        if run == 1:
                            await page.goto(origin + "/signin", timeout=10_000)
                        response = await page.goto(origin + "/status", timeout=10_000)
                        if response is None or not response.ok or not (await response.json()).get("signed_in"):
                            return "FIREFOX_PROFILE_PERSISTENCE_FAILED"
                    finally:
                        await context.close()
        return "PASS"
    except Exception as error:
        if diagnostics:
            report_failure("firefox", stage, error)
        return "FIREFOX_PREFLIGHT_FAILED"
    finally:
        await runner.cleanup()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--diagnostics", action="store_true", help="Print fixed offline failure codes")
    args = parser.parse_args()
    try:
        result = asyncio.run(asyncio.wait_for(probe(diagnostics=args.diagnostics), timeout=100))
    except TimeoutError:
        result = "FIREFOX_PREFLIGHT_TIMEOUT"
    print(result, flush=True)
    raise SystemExit(0 if result == "PASS" else 1)
