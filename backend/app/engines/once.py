"""A value computed once per process, also when several threads ask for it first."""

from functools import wraps
from threading import Lock


def once(function):
    """Like ``functools.cache`` for a function without arguments, but concurrent first calls wait
    for one computation instead of each running it (the land mask alone takes 1.1 GB)."""
    lock = Lock()
    value: list = []

    @wraps(function)
    def wrapper():
        if not value:
            with lock:
                if not value:
                    value.append(function())
        return value[0]

    def release() -> bool:
        """Forget the value, so its memory can go; the next call computes it again."""
        with lock:
            had = bool(value)
            value.clear()
            return had

    wrapper.loaded = lambda: bool(value)
    wrapper.release = release
    return wrapper
