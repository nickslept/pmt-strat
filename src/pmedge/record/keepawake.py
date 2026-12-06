"""Keep Windows from going to sleep while the recorder runs (no-op elsewhere).

Uses SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED). This stops idle sleep; it does not stop
sleep from closing the lid or pressing the power button.
"""

from __future__ import annotations

import logging
import sys

log = logging.getLogger(__name__)

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001


def _set(flags: int) -> bool:
    if sys.platform != "win32":
        return False
    try:
        import ctypes

        return bool(ctypes.windll.kernel32.SetThreadExecutionState(flags))  # type: ignore[attr-defined]
    except Exception as e:  # pragma: no cover - Windows only
        log.warning("keep-awake call failed: %s", e)
        return False


def acquire() -> bool:
    ok = _set(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)
    if ok:
        log.info("keep-awake on (Windows idle sleep blocked while the recorder runs)")
    return ok


def release() -> bool:
    ok = _set(ES_CONTINUOUS)
    if ok:
        log.info("keep-awake released")
    return ok


class KeepAwake:
    def __enter__(self) -> KeepAwake:
        acquire()
        return self

    def __exit__(self, *exc) -> None:
        release()
