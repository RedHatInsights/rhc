"""Helpers for safely restoring system configuration files after tests."""

import os
from contextlib import contextmanager
from pathlib import Path


def _snapshot(path, seen_symlinks=None):
    path = Path(path)
    if not path.exists() and not path.is_symlink():
        return None

    stat = path.lstat()
    state = {
        "kind": "symlink" if path.is_symlink() else "file",
        "mode": stat.st_mode & 0o7777,
        "uid": stat.st_uid,
        "gid": stat.st_gid,
    }

    if path.is_symlink():
        normalized_path = Path(os.path.abspath(path))
        seen_symlinks = set() if seen_symlinks is None else seen_symlinks
        if normalized_path in seen_symlinks:
            raise ValueError(f"Symlink loop while preserving {path}")

        target = os.readlink(path)
        target_path = Path(target)
        if not target_path.is_absolute():
            target_path = path.parent / target_path
        state["target"] = target
        state["target_state"] = _snapshot(
            target_path, seen_symlinks | {normalized_path}
        )
        state["selinux_context"] = _get_selinux_context(
            path, follow_symlinks=False
        )
    else:
        state["data"] = path.read_bytes()
        state["selinux_context"] = _get_selinux_context(path)
    return state


def _get_selinux_context(path, *, follow_symlinks=True):
    try:
        return os.getxattr(
            path, "security.selinux", follow_symlinks=follow_symlinks
        )
    except (AttributeError, OSError):
        return None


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

    if state["kind"] == "symlink":
        target_path = Path(state["target"])
        if not target_path.is_absolute():
            target_path = path.parent / target_path
        _restore(target_path, state["target_state"])

        link_is_restored = path.is_symlink() and os.readlink(path) == state["target"]
        if not link_is_restored:
            if path.exists() or path.is_symlink():
                _remove_current_path(path)
            path.parent.mkdir(parents=True, exist_ok=True)
            os.symlink(state["target"], path)

        stat = path.lstat()
        if stat.st_uid != state["uid"] or stat.st_gid != state["gid"]:
            os.chown(
                path,
                state["uid"],
                state["gid"],
                follow_symlinks=False,
            )
        if state["selinux_context"] is not None:
            _restore_selinux_context(
                path,
                state["selinux_context"],
                follow_symlinks=False,
            )
        return

    if path.exists() or path.is_symlink():
        _remove_current_path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(state["data"])
    os.chown(path, state["uid"], state["gid"])
    path.chmod(state["mode"])
    if state["selinux_context"] is not None:
        _restore_selinux_context(path, state["selinux_context"])


def _restore_selinux_context(path, expected_context, *, follow_symlinks=True):
    """Restore the saved label or verify it was inherited at file creation.

    A restricted test container may deny setting ``security.selinux`` even
    when the new file already has the expected label. Accept that case only
    after reading back and matching the saved context; otherwise surface the
    restoration failure.
    """
    try:
        os.setxattr(
            path,
            "security.selinux",
            expected_context,
            follow_symlinks=follow_symlinks,
        )
        return
    except (AttributeError, OSError) as set_error:
        message = f"Could not restore SELinux context for {path}"
        try:
            current_context = os.getxattr(
                path,
                "security.selinux",
                follow_symlinks=follow_symlinks,
            )
        except (AttributeError, OSError):
            raise RuntimeError(message) from set_error

        if current_context != expected_context:
            raise RuntimeError(message) from set_error


@contextmanager
def preserve_files(*paths):
    """Restore file or symlink state, including target data and metadata."""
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
