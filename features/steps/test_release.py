import json
import os

from behave import given, step, then
import behave.runner

from constants import RELEASEVER_FILE, DEFAULT_PRODUCT_CERT_DIR, PRODUCT_CERT_DIR


@given("releasever file is empty")
def step_impl(context: behave.runner.Context):
    """
    Create empty /etc/dnf/vars/releasever file
    :param context: behave context
    :return: None
    """
    with open(RELEASEVER_FILE, "w") as release_file:
        release_file.write("")


@given("releasever file is deleted")
def step_impl(context: behave.runner.Context):
    """
    Delete releasever file /etc/dnf/vars/releasever, when it exists
    :param context: behave context
    :return: None
    """
    if os.path.exists(RELEASEVER_FILE):
        os.remove(RELEASEVER_FILE)


@step("releasever file contains")
def step_impl(context: behave.runner.Context):
    """
    Create releasever file /etc/dnf/vars/releasever with given content
    :param context: behave context
    :return: None
    """
    with open(RELEASEVER_FILE, "w") as release_file:
        release_file.write(context.text)


@step("releasever file contains expected content")
def step_impl(context: behave.runner.Context):
    """
    Verify that releasever file /etc/dnf/vars/releasever contains expected content
    :param context: behave context
    :return: None
    """
    with open(RELEASEVER_FILE, "r") as release_file:
        assert context.text in release_file.read()


@step("releasever file does not exists")
def step_impl(context: behave.runner.Context):
    """
    Verify that releasever file /etc/dnf/vars/releasever does not exist
    :param context: behave context
    :return: None
    """
    assert not os.path.exists(RELEASEVER_FILE)


@step("system has no default product certificate installed")
def step_impl(context: behave.runner.Context):
    """
    Verify that no product certificate is installed
    :param context: behave context
    :return: None
    """
    assert os.path.exists(DEFAULT_PRODUCT_CERT_DIR), f"Directory {DEFAULT_PRODUCT_CERT_DIR} does not exist"
    assert len(os.listdir(DEFAULT_PRODUCT_CERT_DIR)) == 0, f"Directory {DEFAULT_PRODUCT_CERT_DIR} is not empty"


@step("system has no product certificate installed")
def step_impl(context: behave.runner.Context):
    """
    Verify that no product certificate is installed
    :param context: behave context
    :return: None
    """
    assert os.path.exists(PRODUCT_CERT_DIR), f"Directory {PRODUCT_CERT_DIR} does not exist"
    assert len(os.listdir(PRODUCT_CERT_DIR)) == 0, f"Directory {PRODUCT_CERT_DIR} is not empty"


@step("available releases list is not empty")
@then("available releases list is not empty")
def step_impl(context: behave.runner.Context):
    """
    Verify that GetAvailableReleases returned a non-empty list of releases.
    The testing candlepin container now provides releases for Fedora 45, 46,
    etc., so an empty list is no longer expected when a product certificate
    is installed.
    :param context: behave context
    :return: None
    """
    try:
        result = json.loads(context.cmd_stdout)
    except json.JSONDecodeError as e:
        raise AssertionError(f"Failed to decode JSON {context.cmd_stdout!r}: {e}")
    assert "releases" in result, f"Response missing 'releases' key: {result}"
    releases = result["releases"]
    assert isinstance(releases, list), f"Expected 'releases' to be a list, got {type(releases).__name__}: {releases}"
    assert len(releases) > 0, f"Expected non-empty releases list, got {releases}"


@step("available releases contains release for the system")
@then("available releases contains release for the system")
def step_impl(context: behave.runner.Context):
    """
    Verify that GetAvailableReleases response contains the release matching
    the current system's VERSION_ID from /etc/os-release. This avoids hardcoding
    a distribution-specific release (e.g. "45") which would fail on other
    Fedora/RHEL versions.
    :param context: behave context
    :return: None
    """
    # Read VERSION_ID from /etc/os-release (same parsing as fixtures.py)
    os_info = {}
    try:
        with open("/etc/os-release", "r") as f:
            for line in f:
                line = line.strip()
                if "=" in line:
                    key, value = line.split("=", 1)
                    os_info[key] = value.strip('"').strip("'")
    except FileNotFoundError as e:
        raise AssertionError(f"Failed to read /etc/os-release: {e}")

    version_id = os_info.get("VERSION_ID")
    assert version_id, f"VERSION_ID not found in /etc/os-release: {os_info}"

    # Use only the major version (e.g. "10.4" -> "10")
    major_version = version_id.split(".", 1)[0]

    try:
        result = json.loads(context.cmd_stdout)
    except json.JSONDecodeError as e:
        raise AssertionError(f"Failed to decode JSON {context.cmd_stdout!r}: {e}")
    assert "releases" in result, f"Response missing 'releases' key: {result}"
    releases = result["releases"]
    assert isinstance(releases, list), f"Expected 'releases' to be a list, got {type(releases).__name__}: {releases}"
    assert major_version in releases, (
        f"Expected release '{major_version}' (VERSION_ID from /etc/os-release) "
        f"not found in releases list {releases}. OS info: {os_info}"
    )
