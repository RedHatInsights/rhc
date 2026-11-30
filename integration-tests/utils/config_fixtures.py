"""Load configuration text fixtures used by integration tests."""

import re
from pathlib import Path


_FIXTURE_DIR = Path(__file__).resolve().parents[1] / "fixtures"
_PLACEHOLDER = re.compile(r"@[A-Z][A-Z0-9_]*@")


def read_config_fixture(fixture_name, **values):
    """Read a config fixture and replace its explicit ``@NAME@`` tokens."""
    content = (_FIXTURE_DIR / fixture_name).read_text(encoding="utf-8")
    for placeholder, value in values.items():
        content = content.replace(f"@{placeholder}@", str(value))

    unresolved = _PLACEHOLDER.findall(content)
    if unresolved:
        raise ValueError(
            f"Unresolved config fixture placeholders in {fixture_name}: {unresolved}"
        )
    return content
