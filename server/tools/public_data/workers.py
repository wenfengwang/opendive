from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context


def workers(count: int, **options) -> ProcessPoolExecutor:
    """New processes, not copies of this one: a copy waits forever for a lock that another thread held when the copy was made."""
    return ProcessPoolExecutor(count, mp_context=get_context("spawn"), **options)
