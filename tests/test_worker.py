# SPDX-License-Identifier: GPL-3.0-or-later
import threading

from monitor_control import worker as worker_module
from monitor_control.ddc import DdcError
from monitor_control.worker import Worker


def direct(callback):
    """Runs the hand-back at once on the worker thread, in place of GLib.idle_add."""
    callback()


def finish(worker):
    worker.stop()
    assert worker.join(timeout=2)


def test_jobs_run_in_order_on_one_thread():
    worker = Worker(deliver=direct)
    seen = []
    for n in range(3):
        worker.submit(lambda n=n: seen.append((n, threading.get_ident())))
    finish(worker)
    assert [n for n, _ in seen] == [0, 1, 2]
    assert len({ident for _, ident in seen}) == 1
    assert seen[0][1] != threading.get_ident()


def test_results_reach_on_done():
    worker = Worker(deliver=direct)
    results = []
    worker.submit(pow, 2, 5, on_done=results.append)
    finish(worker)
    assert results == [32]


def test_submit_latest_drops_a_replaced_job():
    worker = Worker(deliver=direct)
    release = threading.Event()
    written = []
    worker.submit(release.wait)
    worker.submit_latest(("write", 13, 0x10), written.append, 30)
    worker.submit_latest(("write", 13, 0x10), written.append, 40)
    worker.submit_latest(("write", 13, 0x12), written.append, 50)
    release.set()
    finish(worker)
    assert written == [40, 50]


def test_submit_latest_runs_again_after_the_first_finished():
    worker = Worker(deliver=direct)
    written = []
    first_done = threading.Event()
    worker.submit_latest("brightness", written.append, 30, on_done=lambda _: first_done.set())
    assert first_done.wait(timeout=2)
    worker.submit_latest("brightness", written.append, 40)
    finish(worker)
    assert written == [30, 40]


def test_errors_reach_on_error():
    worker = Worker(deliver=direct)
    errors = []

    def fail():
        raise DdcError("No monitor detected on bus /dev/i2c-13")

    worker.submit(fail, on_error=errors.append)
    finish(worker)
    assert [str(e) for e in errors] == ["No monitor detected on bus /dev/i2c-13"]


class RecordingLog:
    def __init__(self):
        self.messages = []

    def exception(self, message, *args):
        self.messages.append(message % args)


# A stand-in logger instead of caplog: ROS 2's launch_testing pytest plugin, when installed,
# reconfigures logging so caplog sees nothing.
def test_a_failing_job_without_on_error_is_logged_and_the_thread_goes_on(monkeypatch):
    log = RecordingLog()
    monkeypatch.setattr(worker_module, "log", log)
    worker = Worker(deliver=direct)
    after = []
    worker.submit(int, "not a number")
    worker.submit(after.append, "next job")
    finish(worker)
    assert log.messages == ["ddcutil job int failed"]
    assert after == ["next job"]


def test_stop_ends_the_thread():
    worker = Worker(deliver=direct)
    worker.stop()
    assert worker.join(timeout=2)
