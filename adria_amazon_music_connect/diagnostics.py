"""Report fixed diagnostic codes for the offline browser probes."""
from __future__ import annotations

import errno
import re
import shutil
from pathlib import Path


def failure_codes(error: Exception) -> tuple[str, ...]:
    message = str(error).lower()
    codes = []
    if "no usable sandbox" in message or "suid sandbox helper" in message:
        codes.append("SANDBOX_UNAVAILABLE")
    if ("failed to move to new namespace" in message or "failed to unshare" in message
            or "cancreateusernamespace" in message and "eperm" in message):
        codes.append("NAMESPACE_SETUP_FAILED")
    if isinstance(error, PermissionError) or any(
        marker in message for marker in ("operation not permitted", "permission denied", "eperm")
    ):
        codes.append("PERMISSION_DENIED")
    if "error while loading shared libraries" in message or "missing dependencies" in message:
        codes.append("DEPENDENCY_MISSING")
    if "executable doesn't exist" in message or isinstance(error, FileNotFoundError):
        codes.append("EXECUTABLE_MISSING")
    if ("profile is in use" in message or "profile is locked" in message
            or "already running, but is not responding" in message):
        codes.append("PROFILE_IN_USE")
    if getattr(error, "errno", None) == errno.EAGAIN or (
        "resource temporarily unavailable" in message or "eagain" in message
    ):
        codes.append("RESOURCE_UNAVAILABLE")
    if isinstance(error, TimeoutError) or "timeout" in type(error).__name__.lower():
        codes.append("TIMEOUT")
    signal = re.search(r"signal=(sigabrt|sigbus|sigkill|sigsegv|sigsys|sigterm)\b", message)
    if signal:
        codes.append(signal[1].upper())
    if "targetclosed" in type(error).__name__.lower():
        codes.append("TARGET_CLOSED")
    return tuple(codes) or ("UNCLASSIFIED",)


def report_failure(engine: str, stage: str, error: Exception) -> None:
    # Never print the exception, command line, page contents, environment or paths.
    print(f"{engine} stage={stage} evidence={','.join(failure_codes(error))}", flush=True)
    for filename, counter in (("memory.events", "oom"), ("memory.events", "oom_kill"),
                              ("pids.events", "max")):
        try:
            events = Path("/sys/fs/cgroup", filename).read_text()
        except OSError:
            continue
        match = re.search(rf"^{counter} ([0-9]+)$", events, re.MULTILINE)
        if match:
            print(f"cgroup {filename} {counter}={match[1]}", flush=True)
    try:
        shared_memory = shutil.disk_usage("/dev/shm").free
    except OSError:
        return
    print(f"shm_free_bytes={shared_memory}", flush=True)
