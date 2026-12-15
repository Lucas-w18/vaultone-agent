"""One model run at a time on this machine, across processes.

The GPU holds one big model. A phone chat, a scheduled agent and the commerce
scout each load the model they need and unload the others, so two of them at
once would evict each other's model mid-answer. Every model run takes this
lock (an OS file lock in the home: released if the process dies) and waits
its turn.

    with model_turn(on_wait=lambda: print("waiting for the model")):
        client.activate(); client.complete(...)
"""
from __future__ import annotations

import os
import time
from contextlib import contextmanager


def _try_lock(f) -> bool:
    try:
        if os.name == "nt":
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


def _unlock(f) -> None:
    try:
        if os.name == "nt":
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(f.fileno(), fcntl.LOCK_UN)
    except OSError:
        pass


def lock_path(home: str | None = None) -> str:
    from .instructions import vaultone_home
    home = home or vaultone_home()
    os.makedirs(home, exist_ok=True)
    return os.path.join(home, "model.lock")


@contextmanager
def model_turn(home: str | None = None, *, timeout: float = 3600.0, poll: float = 0.5, on_wait=None):
    f = open(lock_path(home), "a+")
    try:
        if not _try_lock(f):
            if on_wait:
                on_wait()
            deadline = time.monotonic() + timeout
            while not _try_lock(f):
                if time.monotonic() > deadline:
                    raise TimeoutError("the model stayed busy for too long")
                time.sleep(poll)
        try:
            yield
        finally:
            _unlock(f)
    finally:
        f.close()
