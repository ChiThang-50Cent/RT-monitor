"""Admission leases for the appliance presenter.

The reboot helper takes an exclusive `flock` on `/run/surface-reboot.lock`
before it inspects mounts and processes. The receiver and its cursor channel
take a **shared** `flock` and keep it for their whole lifetime, so the helper
cannot reach the reset while a presentation session is admitted, and a session
cannot start while a transition holds the exclusive lock.

The lock file is created root-owned at boot by `/etc/init.d/surface-lock`.
Its existence is not the signal: the lock is the flock, which the kernel
releases when a process dies. A missing or non-regular lock file is a hard
refusal, because the guard cannot then prove admission is allowed.

Only the standard library is used: the receiver imports this before GStreamer.
"""

import errno
import fcntl
import json
import os
import stat

LOCK_PATH = "/run/surface-reboot.lock"
APPLIANCE_MARKER = b"appliance.release="
CMDLINE = "/proc/cmdline"

_lease_fd = None


def _open_readonly(path):
    # O_NONBLOCK: a FIFO at the lock path must not block admission.
    # O_NOFOLLOW: a symlink there is not the lock (ELOOP -> refuse).
    return os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)


def _regular(fd):
    return stat.S_ISREG(os.fstat(fd).st_mode)


def appliance_mode(cmdline=None):
    """True on the appliance (its kernel cmdline carries appliance.release=).

    Nura and other systems have no lock service and must keep working; the
    mandatory lease applies only where the appliance marker exists. If the
    cmdline cannot be read, assume the appliance and fail closed.
    """
    if cmdline is None:
        try:
            with open(CMDLINE, "rb") as stream:
                cmdline = stream.read(65536)
        except OSError:
            return True
    if isinstance(cmdline, str):
        cmdline = cmdline.encode("ascii", "replace")
    return APPLIANCE_MARKER in cmdline


def acquire_lease(path=LOCK_PATH, cmdline=None):
    """Take the shared admission lease and hold it for this process's lifetime.

    On Nura/other non-appliance systems (no appliance cmdline marker) this is a
    no-op: there is no lock service and the receiver must still run. On the
    appliance it is mandatory and fails closed.

    Returns (True, None) on success. On failure returns (False, reason) and
    leaves no descriptor open. Calling it twice is a no-op.
    """
    global _lease_fd
    if _lease_fd is not None:
        return True, None
    if not appliance_mode(cmdline):
        return True, None
    try:
        fd = _open_readonly(path)
    except FileNotFoundError:
        return False, "admission lock file is missing"
    except OSError as exc:
        return False, "cannot open admission lock: %s" % exc
    try:
        if not _regular(fd):
            os.close(fd)
            return False, "admission lock is not a regular file"
        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except OSError as exc:
        os.close(fd)
        if exc.errno in (errno.EACCES, errno.EAGAIN):
            return False, "reboot transition in progress"
        return False, "cannot lock admission lock: %s" % exc
    _lease_fd = fd
    return True, None


def release_lease():
    """Release a held lease (tests and orderly shutdown only)."""
    global _lease_fd
    if _lease_fd is None:
        return
    fd, _lease_fd = _lease_fd, None
    try:
        fcntl.flock(fd, fcntl.LOCK_UN)
    except OSError:
        pass
    try:
        os.close(fd)
    except OSError:
        pass


def probe(path=LOCK_PATH):
    """True when nobody holds the lock, i.e. an exclusive lock can be taken.

    Used by tests and diagnostics. A missing file is free; an unreadable or
    non-regular path is reported as busy (fail closed).
    """
    try:
        fd = os.open(path, os.O_RDWR | os.O_NONBLOCK | os.O_NOFOLLOW)
    except FileNotFoundError:
        return True
    except OSError:
        return False
    try:
        if not _regular(fd):
            return False
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return False
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        except OSError:
            pass
        return True
    finally:
        os.close(fd)


def describe(path=LOCK_PATH):
    """Return a small, non-sensitive description of the lock for diagnostics.

    Never blocks on a FIFO and never follows a symlink: the refusal path must
    not be a denial-of-service against the receiver's own error output.
    """
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    except OSError:
        return {"maintenance_lock": path, "helper_pid": None}
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != 0:
            return {"maintenance_lock": path, "helper_pid": None}
        data = os.read(fd, 65536)
    except OSError:
        return {"maintenance_lock": path, "helper_pid": None}
    finally:
        os.close(fd)
    try:
        record = json.loads(data or b"{}")
        return {"maintenance_lock": path, "helper_pid": int(record.get("pid", 0))}
    except (ValueError, TypeError):
        return {"maintenance_lock": path, "helper_pid": None}


def refusal(reason="admission refused", path=LOCK_PATH):
    """Return the JSON object the presenter prints when it refuses to start."""
    return {"event": "refused", "reason": reason, **describe(path)}
