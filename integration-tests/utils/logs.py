"""Shared helpers for reading test log output."""

from pathlib import Path


def new_log_content(log_path, previous_content):
    """Return log bytes added since the test began, including after rotation."""
    log_path = Path(log_path)
    current_content = log_path.read_bytes() if log_path.exists() else b""
    if current_content.startswith(previous_content):
        current_content = current_content[len(previous_content) :]
    return current_content.decode("utf-8", errors="replace")
