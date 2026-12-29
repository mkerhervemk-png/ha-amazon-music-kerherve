"""Safety gate, not a production connector. No real Amazon connections."""
from __future__ import annotations

import argparse
import asyncio
import html
import os
import shutil
import tempfile
from pathlib import Path

from aiohttp import web

from .diagnostics import failure_codes, report_failure

CPU_LOAD_PER_CORE = 0.65
MIN_AVAILABLE_KIB = 2 * 1024 * 1024
MIN_DISK_BYTES = 4 * 1024**3
INGRESS_IP = "172.30.32.2"


def resource_guard(*, load: float, cpus: int, available_kib: int, free_bytes: int) -> bool:
    return (cpus > 0 and 0 <= load <= CPU_LOAD_PER_CORE * cpus
            and available_kib >= MIN_AVAILABLE_KIB and free_bytes >= MIN_DISK_BYTES)


def host_has_margin() -> bool:
    try:
        meminfo = Path("/proc/meminfo").read_text()
        available = int(next(line.split()[1] for line in meminfo.splitlines()
                             if line.startswith("MemAvailable:")))
        return resource_guard(load=os.getloadavg()[0], cpus=os.cpu_count() or 0,
                              available_kib=available, free_bytes=shutil.disk_usage("/tmp").free)
    except (OSError, ValueError, StopIteration, IndexError):
        return False


def trusted_ingress(peer: str | None) -> bool:
    return peer == INGRESS_IP


def sandbox_flags(text: str) -> bool:
    """Require Chromium's positive status plus actual seccomp-BPF renderer sandbox."""
    normalized = " ".join(text.lower().split())
    # Chromium's diagnostic page includes these explicit rows.
    return ("seccomp-bpf sandbox yes" in normalized
            and ("namespace sandbox yes" in normalized or "suid sandbox yes" in normalized)
            and "you are adequately sandboxed" in normalized)


async def probe(*, diagnostics: bool = False) -> str:
    """Real Chromium and synthetic loopback only; fail closed on any error."""
    if os.name != "posix" or os.geteuid() == 0:
        return "UNPRIVILEGED_USER_REQUIRED"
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
        with tempfile.TemporaryDirectory(prefix="adria-probe-") as directory:
            stage = "driver"
            from playwright.async_api import async_playwright

            async with async_playwright() as pw:
                for run in (1, 2):
                    stage = f"launch_{run}"
                    try:
                        context = await pw.chromium.launch_persistent_context(
                            directory, channel="chromium",
                            chromium_sandbox=True, headless=True,
                            accept_downloads=False, timeout=30_000,
                            args=["--disable-background-networking", "--disk-cache-size=16777216"],
                        )
                    except Exception as error:
                        if diagnostics:
                            report_failure("chromium", stage, error)
                        if {"SANDBOX_UNAVAILABLE", "NAMESPACE_SETUP_FAILED"}.intersection(failure_codes(error)):
                            return "CHROMIUM_SANDBOX_BLOCKED_BY_RUNTIME"
                        return "CHROMIUM_SANDBOX_LAUNCH_FAILED"
                    try:
                        stage = f"sandbox_report_{run}"
                        page = context.pages[0] if context.pages else await context.new_page()
                        await page.goto("chrome://sandbox/", timeout=10_000)
                        if not sandbox_flags(await page.locator("body").inner_text(timeout=10_000)):
                            return "CHROMIUM_SANDBOX_NOT_CONFIRMED"
                        stage = f"browser_session_{run}"
                        if run == 1:
                            await page.goto(origin + "/signin", timeout=10_000)
                        response = await page.goto(origin + "/status", timeout=10_000)
                        if response is None or not response.ok or not (await response.json()).get("signed_in"):
                            return "PROFILE_PERSISTENCE_FAILED"
                    finally:
                        await context.close()
        return "PASS"
    except Exception as error:
        if diagnostics:
            report_failure("chromium", stage, error)
        return "PREFLIGHT_FAILED"
    finally:
        await runner.cleanup()


async def ui() -> None:
    # No automatic browser at all. The diagnostic only starts following a
    # local administrator app start, and never accepts credentials.
    status = "RESOURCE_GUARD_BLOCKED"
    if host_has_margin():
        try:
            status = await asyncio.wait_for(probe(), timeout=100)
        except TimeoutError:
            status = "PREFLIGHT_TIMEOUT"
    print("ADRIA Amazon Music Connect preflight:", status, flush=True)

    @web.middleware
    async def guard(request, handler):
        if not trusted_ingress(request.remote):
            return web.Response(status=403, text="Ingress only")
        response = await handler(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Content-Security-Policy"] = "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'self'"
        return response

    async def index(_request):
        safe = html.escape(status)
        return web.Response(content_type="text/html", text=f"""<!doctype html><html lang="fr"><meta charset="utf-8">
<title>ADRIA Amazon Music Connect</title>
<style>body{{font:16px system-ui;margin:2rem;color:#20303f;background:#f4f6f9}}main{{max-width:42rem;margin:auto;background:white;padding:2rem;border-radius:1rem}}h1{{font-size:1.5rem}}code{{overflow-wrap:anywhere}}</style>
<main><h1>ADRIA Amazon Music Connect</h1><p>Diagnostic de protection, sans connexion Amazon.</p>
<p>Résultat : <code>{safe}</code></p><p>Aucun compte ni cookie Amazon n'a été utilisé. Le navigateur de test est arrêté.</p>
<p>Le connecteur réel ne sera activé que si le sandbox et le budget de ressources sont confirmés.</p></main></html>""")

    app = web.Application(middlewares=[guard], client_max_size=1024)
    app.router.add_get("/", index)
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    try:
        await web.TCPSite(runner, "0.0.0.0", 8099).start()
        await asyncio.Event().wait()
    finally:
        await runner.cleanup()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--probe", action="store_true", help="Run sandbox/persistence gate and exit")
    parser.add_argument("--diagnostics", action="store_true", help="Print fixed offline failure codes")
    args = parser.parse_args()
    if args.probe:
        try:
            result = asyncio.run(asyncio.wait_for(probe(diagnostics=args.diagnostics), timeout=100))
        except TimeoutError:
            result = "PREFLIGHT_TIMEOUT"
        print(result, flush=True)
        raise SystemExit(0 if result == "PASS" else 1)
    if args.diagnostics:
        parser.error("--diagnostics requires --probe")
    asyncio.run(ui())


if __name__ == "__main__":
    main()
