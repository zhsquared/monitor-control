# SPDX-License-Identifier: GPL-3.0-or-later
"""One background thread that runs every ddcutil call, so no two calls share the monitor's bus at once."""

import logging
import queue
import threading
from collections.abc import Callable, Hashable
from dataclasses import dataclass
from typing import Any

from gi.repository import GLib

log = logging.getLogger(__name__)

Deliver = Callable[..., Any]


@dataclass
class _Job:
    fn: Callable[..., Any]
    args: tuple[Any, ...]
    on_done: Callable[[Any], Any] | None
    on_error: Callable[[Exception], Any] | None
    key: Hashable | None = None
    replaced: bool = False


class Worker:
    """Runs jobs in order on one thread and hands results back through `deliver`.

    `deliver` defaults to GLib.idle_add, which runs the callback on the GTK main loop.
    """

    def __init__(self, deliver: Deliver = GLib.idle_add):
        self._deliver = deliver
        self._queue: queue.Queue[_Job | None] = queue.Queue()
        self._waiting: dict[Hashable, _Job] = {}
        self._lock = threading.Lock()
        self._thread = threading.Thread(target=self._run, name="ddcutil", daemon=True)
        self._thread.start()

    def submit(self, fn, *args, on_done=None, on_error=None) -> None:
        self._queue.put(_Job(fn, args, on_done, on_error))

    def submit_latest(self, key: Hashable, fn, *args, on_done=None, on_error=None) -> None:
        """Like submit, but replaces a job with the same key that hasn't started yet."""
        job = _Job(fn, args, on_done, on_error, key)
        with self._lock:
            earlier = self._waiting.get(key)
            if earlier is not None:
                earlier.replaced = True
            self._waiting[key] = job
        self._queue.put(job)

    def stop(self) -> None:
        """Ends the thread after the current job; returns without waiting for it."""
        self._queue.put(None)

    def join(self, timeout: float | None = None) -> bool:
        """Waits for the thread to end; returns whether it has."""
        self._thread.join(timeout)
        return not self._thread.is_alive()

    def _run(self) -> None:
        while (job := self._queue.get()) is not None:
            with self._lock:
                if job.replaced:
                    continue
                if job.key is not None:
                    del self._waiting[job.key]
            try:
                result = job.fn(*job.args)
            # Any exception, so a bug in one job can't end the thread that every later call needs.
            except Exception as e:
                if job.on_error is not None:
                    self._hand_back(job.on_error, e)
                else:
                    log.exception("ddcutil job %s failed", getattr(job.fn, "__name__", job.fn))
                continue
            if job.on_done is not None:
                self._hand_back(job.on_done, result)

    def _hand_back(self, callback: Callable[[Any], Any], value: Any) -> None:
        def call_once():
            callback(value)
            # GLib.idle_add calls a callback again while it returns a true value.
            return GLib.SOURCE_REMOVE

        self._deliver(call_once)
