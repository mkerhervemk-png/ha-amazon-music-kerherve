"""Protect persisted session credentials from obsolete client callbacks."""

from collections.abc import Callable


class SessionPersistence:
    """Compare-and-set: never replace credentials from a newer reconfiguration."""

    def __init__(
        self,
        initial: str,
        read: Callable[[], str | None],
        write: Callable[[str], None],
    ) -> None:
        self._last = initial
        self._read = read
        self._write = write

    def __call__(self, value: str) -> None:
        if self._read() != self._last:
            return
        if value != self._last:
            self._write(value)
            self._last = value
