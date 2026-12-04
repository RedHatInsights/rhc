"""Helpers for safely restoring system configuration files after tests."""

import os
from contextlib import contextmanager
from pathlib import Path


def _snapshot(path):
    path = Path(path)
    if not path.exists() and not path.is_symlink():
        return None

    stat = path.lstat()
    state = {
        "data": path.read_bytes(),
        "mode": stat.st_mode & 0o7777,
        "uid": stat.st_uid,
        "gid": stat.st_gid,
    }
    try:
        state["selinux_context"] = os.getxattr(path, "security.selinux")
    except (AttributeError, OSError):
        state["selinux_context"] = None
    return state


def _remove_current_path(path):
    if path.is_symlink() or (path.exists() and not path.is_dir()):
        path.unlink()
    elif path.is_dir():
        path.rmdir()


def _restore(path, state):
    path = Path(path)
    if state is None:
        if path.exists() or path.is_symlink():
            _remove_current_path(path)
        return

    if path.exists() or path.is_symlink():
        _remove_current_path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(state["data"])
    os.chown(path, state["uid"], state["gid"])
    path.chmod(state["mode"])
    if state["selinux_context"] is not None:
        _restore_selinux_context(path, state["selinux_context"])


def _restore_selinux_context(path, expected_context):
    """Restore the saved label or verify it was inherited at file creation.

    A restricted test container may deny setting ``security.selinux`` even
    when the new file already has the expected label. Accept that case only
    after reading back and matching the saved context; otherwise surface the
    restoration failure.
    """
    try:
        os.setxattr(path, "security.selinux", expected_context)
        return
    except (AttributeError, OSError) as set_error:
        message = f"Could not restore SELinux context for {path}"
        try:
            current_context = os.getxattr(path, "security.selinux")
        except (AttributeError, OSError):
            raise RuntimeError(message) from set_error

        if current_context != expected_context:
            raise RuntimeError(message) from set_error


@contextmanager
def preserve_files(*paths):
    """Restore bytes, ownership, mode, and SELinux context after a test."""
    states = [(Path(path), _snapshot(path)) for path in paths]
    try:
        yield
    finally:
        first_error = None
        for path, state in reversed(states):
            try:
                _restore(path, state)
            except Exception as error:  # attempt every restore before surfacing a failure
                if first_error is None:
                    first_error = error
        if first_error is not None:
            raise first_error
