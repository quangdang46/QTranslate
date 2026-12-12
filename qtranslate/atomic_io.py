"""Atomic, race-safe JSON/text persistence shared by config/secrets/history.

Before this module every store wrote ``path + ".tmp"`` -- one fixed tmp
name shared by every thread and process. Two concurrent saves (options
page + tray persist, two history pushes) interleaved writes into the
same tmp file and ``os.replace`` then published whichever half-written
mix won; load-modify-save sequences also lost each other's updates.

Contract here:
- tmp names are unique per writer (pid + thread id + uuid).
- ``locked(path)`` serializes a whole load-modify-save critical section
  across threads (per-path RLock) AND processes (advisory lock file:
  fcntl.flock on POSIX, msvcrt.locking on Windows). Re-entrant for the
  holding thread so ``load()`` inside ``update()`` cannot self-deadlock.
- ``atomic_write_text`` fsyncs before the atomic replace and cleans its
  tmp up on failure.
"""
import contextlib
import os
import threading
import time
import uuid

_registry_lock = threading.Lock()
_locks = {}          # abspath -> threading.RLock
_depth = {}          # (abspath, thread ident) -> [depth, lock fh]


def _thread_lock(path):
    key = os.path.abspath(path)
    with _registry_lock:
        lock = _locks.get(key)
        if lock is None:
            lock = _locks[key] = threading.RLock()
        return key, lock


def _file_lock(lock_path):
    """Advisory exclusive lock; returns the open handle or None.

    Best-effort: a filesystem that refuses locking must not stop the
    app persisting settings -- the thread lock still applies.
    """
    try:
        fh = open(lock_path, "a+b")
    except OSError:
        return None
    try:
        if os.name == "nt":
            import msvcrt
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
    except Exception:
        try:
            fh.close()
        except Exception:
            pass
        return None
    return fh


def _file_unlock(fh):
    if fh is None:
        return
    try:
        if os.name == "nt":
            import msvcrt
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
    except Exception:
        pass
    try:
        fh.close()
    except Exception:
        pass


@contextlib.contextmanager
def locked(path):
    """Serialize access to ``path`` across threads and processes."""
    key, lock = _thread_lock(path)
    ident = threading.get_ident()
    with lock:
        with _registry_lock:
            entry = _depth.get((key, ident))
            if entry is not None:
                entry[0] += 1
                fh = None
                nested = True
            else:
                entry = _depth[(key, ident)] = [1, None]
                nested = False
        if not nested:
            directory = os.path.dirname(key)
            if directory:
                try:
                    os.makedirs(directory, exist_ok=True)
                except OSError:
                    pass
            entry[1] = _file_lock(key + ".lock")
        try:
            yield
        finally:
            with _registry_lock:
                entry[0] -= 1
                last = entry[0] <= 0
                if last:
                    _depth.pop((key, ident), None)
            if last:
                _file_unlock(entry[1])


def unique_tmp(path):
    return "%s.tmp.%d.%d.%s" % (path, os.getpid(),
                                threading.get_ident(),
                                uuid.uuid4().hex[:12])


def atomic_write_text(path, text, mode=None):
    """Write ``text`` to ``path`` atomically; no shared tmp, no partial
    file ever visible at ``path``."""
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    tmp = unique_tmp(path)
    try:
        with open(tmp, "w", encoding="utf-8", newline="") as fh:
            fh.write(text)
            fh.flush()
            try:
                os.fsync(fh.fileno())
            except OSError:
                pass
        if mode is not None and os.name != "nt":
            try:
                os.chmod(tmp, mode)
            except OSError:
                pass
        # On Windows os.replace raises PermissionError (sharing
        # violation) while another process holds the destination --
        # antivirus/search indexer routinely open a just-written
        # Options.json for a few hundred ms, and write-through callers
        # swallow the error, silently losing the setting. Retry
        # briefly; a lock outlasting the backoff is a real error.
        delay = 0.01
        for attempt in range(8):
            try:
                os.replace(tmp, path)
                break
            except PermissionError:
                if attempt == 7:
                    raise
                time.sleep(delay)
                delay *= 2
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
