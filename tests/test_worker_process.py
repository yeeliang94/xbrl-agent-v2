"""Files are read in worker processes: a file that hangs or fails stops its worker, never the server."""
from __future__ import annotations

import asyncio
import logging
import os
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from app.utils import file_worker as fw


class Refusal(ValueError):
    pass


# Run inside a worker by name ------------------------------------------------------

def double(n):
    return n * 2


def process_id(wait=0.0):
    time.sleep(wait)
    return os.getpid()


def environment():
    return dict(os.environ)


def refuse(sentence):
    raise Refusal(sentence)


def fault():
    raise KeyError("a fault")


def no_memory():
    raise MemoryError


def crash():
    os._exit(3)


def an_object():
    return threading.Event        # a name the answer's reader would have to import


def grow():
    fw._held = lambda: fw.GROWN + 1


def prints():
    os.write(1, b"a library's own words")
    print("and Python's")
    return "answered"


@pytest.fixture(autouse=True)
def _no_worker_left():
    yield
    fw.stop_all()


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def _gone(pid: int, within: float = 10) -> bool:
    ends = time.monotonic() + within
    while _alive(pid) and time.monotonic() < ends:
        time.sleep(0.05)
    return not _alive(pid)


def test_a_call_runs_in_another_process_which_is_used_again():
    first = fw.run(process_id, seconds=20)
    assert first != os.getpid()
    assert fw.run(process_id, seconds=20) == first
    assert fw.run(double, b"ab", seconds=20) == b"abab"


def test_a_call_over_its_time_is_stopped_and_the_next_one_works(caplog):
    stuck = fw.run(process_id, seconds=20)
    started = time.monotonic()
    with caplog.at_level(logging.WARNING), pytest.raises(fw.TookTooLong, match="took too long to read"):
        fw.run(process_id, 60, seconds=0.5)
    assert time.monotonic() - started < 10
    assert _gone(stuck)
    assert "over its time" in caplog.text
    assert fw.run(double, 2, seconds=20) == 4


def test_a_worker_that_crashes_is_replaced():
    with pytest.raises(fw.NotRead, match="could not be read safely"):
        fw.run(crash, seconds=20)
    assert fw.run(double, 2, seconds=20) == 4


def test_a_refusal_arrives_as_itself_and_a_fault_with_its_traceback():
    with pytest.raises(Refusal, match="^One plain sentence.$"):
        fw.run(refuse, "One plain sentence.", seconds=20, refusals=(Refusal,))
    with pytest.raises(ValueError, match="One plain sentence"):      # named by the class it is built on
        fw.run(refuse, "One plain sentence.", seconds=20, refusals=(ValueError,))
    with pytest.raises(fw.WorkerError, match="a fault") as failure:
        fw.run(fault, seconds=20)
    where = failure.value.worker_frames
    assert any("tests/test_worker_process.py" in line and "in fault (KeyError)" in line for line in where)
    assert "a fault" not in " ".join(where)      # an error's words can be the document's
    with pytest.raises(fw.NotRead):
        fw.run(no_memory, seconds=20)


def test_a_worker_is_given_no_secret(monkeypatch):
    for name in ("SESSION_SECRET", "OPENAI_API_KEY", "ANYTHING_ELSE"):
        monkeypatch.setenv(name, "not-for-a-worker")
    fw.stop_all()
    assert "not-for-a-worker" not in fw.run(environment, seconds=20).values()


def test_an_answer_cannot_bring_in_a_class_or_function():
    with pytest.raises(fw.NotRead):
        fw.run(an_object, seconds=20)
    assert fw.run(double, 2, seconds=20) == 4


def test_what_a_library_prints_does_not_spoil_the_answer():
    assert fw.run(prints, seconds=20) == "answered"


def test_many_threads_share_a_few_workers_and_whole_files_leave_a_place_for_pages():
    with ThreadPoolExecutor(12) as pool:
        used = set(pool.map(lambda _: fw.run(process_id, 0.05, seconds=20), range(24)))
        assert len(used) <= fw.WORKERS
        slow = [pool.submit(fw.run, process_id, 3, seconds=20, slow=True) for _ in range(fw.WORKERS)]
        time.sleep(0.3)
        started = time.monotonic()
        fw.run(process_id, seconds=20)
        assert time.monotonic() - started < 2
        assert all(job.result() for job in slow)


def test_a_call_that_finds_no_place_is_told_so_after_a_while(monkeypatch):
    monkeypatch.setattr(fw, "WAIT_SECONDS", 0.3)
    with ThreadPoolExecutor(fw.WORKERS) as pool:
        held = [pool.submit(fw.run, process_id, 3, seconds=20) for _ in range(fw.WORKERS)]
        time.sleep(1)
        with pytest.raises(fw.Busy, match="try again in a minute"):
            fw.run(double, 2, seconds=20)
        assert all(job.result() for job in held)
    assert fw.run(double, 2, seconds=20) == 4


def test_whole_files_past_the_line_are_turned_away_at_once(monkeypatch):
    """Each one waiting holds a thread that signing in needs too."""
    monkeypatch.setattr(fw, "_slow_line", threading.BoundedSemaphore(1))
    with ThreadPoolExecutor(1) as pool:
        held = pool.submit(fw.run, process_id, 3, seconds=20, slow=True)
        time.sleep(0.5)
        started = time.monotonic()
        with pytest.raises(fw.Busy):
            fw.run(double, 2, seconds=20, slow=True)
        assert time.monotonic() - started < 1
        assert held.result()
    assert fw.run(double, 2, seconds=20, slow=True) == 4


def test_background_work_waits_its_turn_where_a_request_is_turned_away(monkeypatch):
    monkeypatch.setattr(fw, "WAIT_SECONDS", 0.2)
    monkeypatch.setattr(fw, "_slow_line", threading.BoundedSemaphore(1))
    with ThreadPoolExecutor(fw.WORKERS) as pool:
        held = [pool.submit(fw.run, process_id, 2, seconds=20) for _ in range(fw.WORKERS)]
        fw._slow_line.acquire()
        time.sleep(0.5)
        with fw.patient():
            assert fw.run(double, 2, seconds=20, slow=True) == 4
        assert all(job.result() for job in held)


async def test_waiting_for_a_worker_leaves_the_threads_that_sign_people_in(monkeypatch):
    asyncio.get_running_loop().set_default_executor(ThreadPoolExecutor(1))
    with fw.patient():
        waiting = [asyncio.ensure_future(fw.in_thread(fw.run, process_id, 1, seconds=20)) for _ in range(6)]
    await asyncio.sleep(0.2)
    started = time.monotonic()
    await asyncio.to_thread(time.monotonic)
    assert time.monotonic() - started < 0.5
    assert all(await asyncio.gather(*waiting))


async def test_a_file_is_never_read_on_the_thread_that_serves_everyone():
    with pytest.raises(RuntimeError, match="in_thread"):
        fw.run(double, 2, seconds=20)
    assert await fw.in_thread(fw.run, double, 2, seconds=20) == 4


def test_a_worker_that_has_grown_large_is_replaced():
    first = fw.run(process_id, seconds=20)
    fw.run(grow, seconds=20)
    assert fw.run(process_id, seconds=20) != first


def test_the_workers_together_leave_the_server_its_memory(monkeypatch):
    gigabyte = 1024 ** 3
    for workers, machine in ((2, int(1.75 * gigabyte)), (3, 4 * gigabyte)):
        monkeypatch.setattr(fw, "WORKERS", workers)
        assert 345 * 1024 ** 2 < fw.memory_limit(machine) <= 0.7 * machine / workers
    assert fw.memory_limit(64 * gigabyte) == fw.MEMORY_BYTES


def test_a_worker_is_replaced_after_its_share_of_jobs(monkeypatch):
    monkeypatch.setattr(fw, "JOBS_EACH", 2)
    assert len({fw.run(process_id, seconds=20) for _ in range(4)}) == 2


@pytest.mark.skipif(sys.platform == "win32", reason="kills with a POSIX signal")
def test_workers_go_when_the_server_is_killed():
    code = ("from app.utils import file_worker as fw; from tests.test_worker_process import process_id; import time; "
            "print(fw.run(process_id, seconds=20), flush=True); time.sleep(60)")
    server = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True)
    try:
        worker = int(server.stdout.readline())
        assert _alive(worker)
    finally:
        server.kill()
        server.wait()
        server.stdout.close()
    assert _gone(worker)
