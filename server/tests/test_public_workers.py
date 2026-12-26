import threading
import time
from pathlib import Path

from public_data import workers

held = threading.Lock()


def gets_it() -> bool:
    return held.acquire(timeout=5)


def test_workers_do_not_wait_for_a_lock_that_another_thread_of_this_process_held():
    """In a copy of this process nobody would ever release it."""
    started = threading.Event()

    def hold():
        with held:
            started.set()
            time.sleep(1)

    thread = threading.Thread(target=hold)
    thread.start()
    started.wait()
    with workers.workers(1) as pool:
        assert pool.submit(gets_it).result()
    thread.join()


def test_nothing_else_starts_processes():
    files = Path(workers.__file__).parent.glob("*.py")
    assert [path.name for path in files if "ProcessPoolExecutor" in path.read_text(encoding="utf-8")] == ["workers.py"]
