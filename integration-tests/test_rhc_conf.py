"""
:casecomponent: rhc
:requirement: RHSS-291300
:subsystemteam: rhel-sst-csi-client-tools
:caseautomation: Automated
:upstream: Yes
"""

import shlex
from pathlib import Path

import pytest

from utils.config_fixtures import read_config_fixture
from utils.config_files import preserve_files
from utils.logs import new_log_content
from utils.constants import (
    CUSTOM_INSIGHTS_INVENTORY_URI,
    CUSTOM_INSIGHTS_INGRESS_URI,
    DEFAULT_INSIGHTS_INGRESS_URI,
    DEFAULT_INSIGHTS_INVENTORY_URI,
    DEFAULT_RPM_CONTENT_URI,
    DEFAULT_SUBSCRIPTIONS_URI,
    EXPLICIT_TEST_PROXY_URI,
    EXIT_CODE_USAGE,
    HOSTED_CA_CERT_NAME,
    HOSTED_SUBSCRIPTION_HOSTNAME,
    INSIGHTS_CLIENT_CONF_PATH,
    LOG_FILE_PATH,
    LEGACY_RHSM_PROXY_HOST,
    LEGACY_RHSM_PROXY_USERNAME,
    LEGACY_RHSM_PROXY_PASSWORD,
    LEGACY_RHSM_PROXY_PORT,
    LEGACY_RHSM_PROXY_URI,
    PACKAGED_RHC_CONF_PATH,
    RHC_CONF_PATH,
    RHC_CONF_EXPECTED_MODE,
    RHC_CONF_SELINUX_TYPE,
    RHSM_CONF_PATH,
    RHSM_DIRECT_CA_PATH,
    RHSM_BASE_CA_DIR,
    RHSM_CA_DIR,
    RHSM_INTERPOLATED_CA_PATH,
    RHSM_LITERAL_NO_PROXY,
    RHSM_LITERAL_PROXY_PASSWORD,
    RHSM_LITERAL_PROXY_USER,
    SATELLITE_HOSTNAME,
    SATELLITE_CA_PATH,
    SATELLITE_CA_CERT_NAME,
    SATELLITE_INSIGHTS_INGRESS_URI,
    SATELLITE_INSIGHTS_INVENTORY_URI,
    SATELLITE_RPM_CONTENT_URI,
    SATELLITE_SUBSCRIPTIONS_URI,
    STAGE_INSIGHTS_INGRESS_URI,
    STAGE_SUBSCRIPTION_HOSTNAME,
    TEST_RHSM_PROXY_HOST,
    TEST_RHSM_PROXY_PORT,
    TEST_RHSM_PROXY_URI,
)
from utils.selinux import is_selinux_disabled, label_type


@pytest.fixture
def rhc_conf_files():
    """Restore test configuration files, including owner, mode, and SELinux label."""
    rhc_path = Path(RHC_CONF_PATH)
    rhsm_path = Path(RHSM_CONF_PATH)
    with preserve_files(RHC_CONF_PATH, RHSM_CONF_PATH, INSIGHTS_CLIENT_CONF_PATH):
        yield rhc_path, rhsm_path


def _hosted_rhsm_conf():
    """Render the hosted rhsm.conf test fixture with shared scalar values."""
    return read_config_fixture(
        "hosted-rhsm.conf",
        HOSTED_SUBSCRIPTION_HOSTNAME=HOSTED_SUBSCRIPTION_HOSTNAME,
        DEFAULT_RPM_CONTENT_URI=DEFAULT_RPM_CONTENT_URI,
        RHSM_CA_DIR=RHSM_CA_DIR,
        HOSTED_CA_CERT_NAME=HOSTED_CA_CERT_NAME,
    )


@pytest.mark.tier1
@pytest.mark.parametrize(
    "hostname, certificate, rhc_extra, expected_ingress, expected_inventory",
    [
        pytest.param(
            HOSTED_SUBSCRIPTION_HOSTNAME, HOSTED_CA_CERT_NAME,
            "",
            (DEFAULT_INSIGHTS_INGRESS_URI, "default"),
            (DEFAULT_INSIGHTS_INVENTORY_URI, "default"),
            id="hosted",
        ),
        pytest.param(
            STAGE_SUBSCRIPTION_HOSTNAME, HOSTED_CA_CERT_NAME, "",
            (STAGE_INSIGHTS_INGRESS_URI, "rhsm.conf"),
            (DEFAULT_INSIGHTS_INVENTORY_URI, "default"),
            id="stage",
        ),
        pytest.param(
            SATELLITE_HOSTNAME, SATELLITE_CA_CERT_NAME,
            "",
            (SATELLITE_INSIGHTS_INGRESS_URI, "rhsm.conf"),
            (SATELLITE_INSIGHTS_INVENTORY_URI, "rhsm.conf"),
            id="satellite",
        ),
        pytest.param(
            SATELLITE_HOSTNAME, SATELLITE_CA_CERT_NAME,
            f'\n[api.insights.ingress]\nuri = "{CUSTOM_INSIGHTS_INGRESS_URI}"\n',
            (CUSTOM_INSIGHTS_INGRESS_URI, "rhc.conf"),
            (SATELLITE_INSIGHTS_INVENTORY_URI, "rhsm.conf"),
            id="explicit-ingress",
        ),
        pytest.param(
            SATELLITE_HOSTNAME, SATELLITE_CA_CERT_NAME,
            f'\n[api.insights.inventory]\nuri = "{CUSTOM_INSIGHTS_INVENTORY_URI}"\n',
            (SATELLITE_INSIGHTS_INGRESS_URI, "rhsm.conf"),
            (CUSTOM_INSIGHTS_INVENTORY_URI, "rhc.conf"),
            id="explicit-inventory",
        ),
        pytest.param(
            SATELLITE_HOSTNAME, SATELLITE_CA_CERT_NAME,
            f'\n[api.subscriptions]\nuri = "https://{STAGE_SUBSCRIPTION_HOSTNAME}/subscription"\n',
            (STAGE_INSIGHTS_INGRESS_URI, "rhc.conf"),
            (DEFAULT_INSIGHTS_INVENTORY_URI, "default"),
            id="effective-stage-target",
        ),
    ],
)
def test_insights_endpoints_from_configuration(
    rhc, rhc_conf_files, hostname, certificate, rhc_extra,
    expected_ingress, expected_inventory,
):
    """
    :id: 8927f853-602e-441a-97f4-b9197d636a0f
    :title: Verify effective Insights endpoints through rhc startup
    :description:
        Load representative hosted, stage, and Satellite configurations through
        the installed rhc command. Verify endpoint URLs and their sources,
        including registration and endpoint overrides.
    :parametrized: yes
    :tags: Tier 1
    :steps:
        1. Back up rhc.conf and rhsm.conf, then write the fixture configurations.
        2. Run rhc with debug logging and a collector info command missing its ID.
        3. Check the newly written endpoint log entries and restore both files.
    :expectedresults:
        1. The representative configuration is written at the standard paths.
        2. Startup loads configuration, then exits with usage code 64.
        3. Both endpoint URLs and sources match; original files are restored.
    """
    rhc_path, rhsm_path = rhc_conf_files
    rhc_path.write_text(
        "[compatibility]\n#interpret-legacy-configurations = true\n" + rhc_extra
    )
    rhsm_path.write_text(f"""[server]
hostname = {hostname}
port = 443
prefix = /subscription
insecure = 0

[rhsm]
ca_cert_dir = {RHSM_CA_DIR}
repo_ca_cert = %(ca_cert_dir)s{certificate}
""")
    result, entries, content = _run_config_startup(rhc)
    assert result.returncode == EXIT_CODE_USAGE, result.stdout + result.stderr
    for endpoint, (uri, source) in (
        ("ingress", expected_ingress), ("inventory", expected_inventory),
    ):
        _assert_log_entry(
            entries,
            content,
            f"effective api.insights.{endpoint}",
            source=source,
            uri=uri,
        )
        if uri in {
            SATELLITE_INSIGHTS_INGRESS_URI,
            SATELLITE_INSIGHTS_INVENTORY_URI,
        }:
            _assert_log_entry(
                entries,
                content,
                f"effective api.insights.{endpoint}",
                ca_path=str(SATELLITE_CA_PATH),
            )


def _parse_log_entries(content):
    return [
        dict(field.split("=", 1) for field in shlex.split(line))
        for line in content.splitlines() if line.strip()
    ]


def _assert_log_entry(entries, content, message, **expected_fields):
    """Assert that a parsed log entry matches its message and selected fields."""
    expected_fields = {
        key.replace("_", "-"): value for key, value in expected_fields.items()
    }
    assert any(
        entry.get("msg") == message
        and all(entry.get(key) == value for key, value in expected_fields.items())
        for entry in entries
    ), f"Missing log entry {message!r} with fields {expected_fields!r}:\n{content}"


def _run_config_startup(rhc):
    """Run a command that loads configuration and return its new log entries."""
    log_path = Path(LOG_FILE_PATH)
    previous_log = log_path.read_bytes() if log_path.exists() else b""
    result = rhc.run("--log-level", "debug", "collector", "info", check=False)
    content = new_log_content(log_path, previous_log)
    return result, _parse_log_entries(content), content


def _effective_config_log_entries(rhc, rhc_path, rhsm_path, rhc_extra, rhsm_text=None):
    """Write configs, run rhc with debug logging, and return parsed log entries.

    Uses a stock hosted rhsm.conf and appends rhc_extra to a minimal rhc.conf,
    then runs an incomplete 'collector info' command so rhc loads and logs its
    effective configuration during startup before exiting with the usage code.
    """
    rhc_path.write_text(
        "[compatibility]\n#interpret-legacy-configurations = true\n" + rhc_extra
    )
    rhsm_path.write_text(rhsm_text or _hosted_rhsm_conf())
    result, entries, content = _run_config_startup(rhc)
    assert result.returncode == EXIT_CODE_USAGE, result.stdout + result.stderr
    return entries, content


@pytest.mark.tier1
def test_insights_ingress_client_cert_from_configuration(rhc, rhc_conf_files):
    """
    :id: 2f1c4b0e-8d3a-4e7c-9a21-6f0b5d4c8e13
    :title: Verify Insights ingress client cert/key through rhc startup
    :description:
        rhc-collector authenticates to the Insights ingress endpoint with the
        consumer identity certificate and key managed by subscription-manager.
        ADR-013 keeps both paths out of rhc.conf, so verify the effective
        cert-path and key-path are the consumer identity ones.
    :tags: Tier 1
    :steps:
        1. Back up rhc.conf and rhsm.conf, then write the fixture configuration.
        2. Run rhc with debug logging and an incomplete collector command.
        3. Check the effective ingress log entry and restore both files.
    :expectedresults:
        1. The configuration is written at the standard paths.
        2. Startup loads configuration, then exits with usage code 64.
        3. The logged cert-path and key-path match; original files are restored.
    """
    rhc_path, rhsm_path = rhc_conf_files
    entries, content = _effective_config_log_entries(rhc, rhc_path, rhsm_path, "")
    _assert_log_entry(
        entries,
        content,
        "effective api.insights.ingress",
        cert_path="/etc/pki/consumer/cert.pem",
        key_path="/etc/pki/consumer/key.pem",
    )


@pytest.mark.tier1
def test_insights_ingress_ca_path_and_tls_verify_from_configuration(rhc, rhc_conf_files):
    """
    :id: 5c8e2a71-3d94-4b60-9f12-7a0e4c1b9d35
    :title: Verify Insights ingress ca-path and tls-verify through rhc startup
    :description:
        Unlike the fixed client identity, the Insights ingress CA bundle and
        TLS verification are configurable in rhc.conf. Verify an explicit
        ca-path and tls-verify are reflected in the effective ingress endpoint.
    :tags: Tier 1
    :steps:
        1. Back up rhc.conf and rhsm.conf, then write an [api.insights.ingress]
           block with an explicit uri, tls-verify, and ca-path.
        2. Run rhc with debug logging and an incomplete collector command.
        3. Check the effective ingress log entry and restore both files.
    :expectedresults:
        1. The configuration is written at the standard paths.
        2. Startup loads configuration, then exits with usage code 64.
        3. The logged ca-path and tls-verify match; original files are restored.
    """
    rhc_path, rhsm_path = rhc_conf_files
    rhc_extra = (
        '\n[api.insights.ingress]\n'
        'uri = "https://ingress.example.com/api/ingress/v1/upload"\n'
        'tls-verify = false\n'
        'ca-path = "/etc/pki/custom-ca.pem"\n'
    )
    entries, content = _effective_config_log_entries(rhc, rhc_path, rhsm_path, rhc_extra)
    _assert_log_entry(
        entries,
        content,
        "effective api.insights.ingress",
        ca_path="/etc/pki/custom-ca.pem",
        tls_verify="false",
    )


@pytest.mark.tier1
@pytest.mark.parametrize(
    "rhc_extra, connect, request_, idle",
    [
        pytest.param("", "30s", "3m0s", "2m0s", id="default-timeouts"),
        pytest.param(
            '\n[http.timeout]\nconnect = 5\nrequest = 60\nidle = 15\n',
            "5s", "1m0s", "15s",
            id="explicit-timeouts",
        ),
    ],
)
def test_http_timeouts_from_configuration(
    rhc, rhc_conf_files, rhc_extra, connect, request_, idle,
):
    """
    :id: b4f1d7a2-6c05-49e8-8a3b-2e9f0d6c1a84
    :title: Verify HTTP timeouts through rhc startup
    :description:
        rhc resolves connect, request, and idle HTTP timeouts from rhc.conf's
        [http.timeout] section. Verify the effective timeouts, both the
        defaults and explicit rhc.conf overrides.
    :parametrized: yes
    :tags: Tier 1
    :steps:
        1. Back up rhc.conf and rhsm.conf, then write the fixture configuration.
        2. Run rhc with debug logging and an incomplete collector command.
        3. Check the effective http timeouts log entry and restore both files.
    :expectedresults:
        1. The configuration is written at the standard paths.
        2. Startup loads configuration, then exits with usage code 64.
        3. The logged connect, request, and idle timeouts match; original
           files are restored.
    """
    rhc_path, rhsm_path = rhc_conf_files
    entries, content = _effective_config_log_entries(rhc, rhc_path, rhsm_path, rhc_extra)
    _assert_log_entry(
        entries,
        content,
        "effective http timeouts",
        connect=connect,
        request=request_,
        idle=idle,
    )


@pytest.mark.tier1
@pytest.mark.parametrize(
    "rhc_extra, expected_tmp_dir",
    [
        pytest.param("", "/var/tmp", id="default-tmp-dir"),
        pytest.param(
            '\n[collector]\ntmp-dir = "/var/cache/rhc"\n',
            "/var/cache/rhc",
            id="explicit-tmp-dir",
        ),
    ],
)
def test_collector_tmp_dir_from_configuration(
    rhc, rhc_conf_files, rhc_extra, expected_tmp_dir,
):
    """
    :id: 7a6d2c51-9b4e-4f08-8c7a-1e2d3f4a5b6c
    :title: Verify collector temp directory through rhc startup
    :description:
        rhc-collector creates its private working directories under the
        collector tmp-dir resolved from rhc.conf. Verify the effective tmp-dir,
        both the default and an explicit rhc.conf override.
    :parametrized: yes
    :tags: Tier 1
    :steps:
        1. Back up rhc.conf and rhsm.conf, then write the fixture configuration.
        2. Run rhc with debug logging and an incomplete collector command.
        3. Check the effective collector log entry and restore both files.
    :expectedresults:
        1. The configuration is written at the standard paths.
        2. Startup loads configuration, then exits with usage code 64.
        3. The logged tmp-dir matches; original files are restored.
    """
    rhc_path, rhsm_path = rhc_conf_files
    entries, content = _effective_config_log_entries(
        rhc, rhc_path, rhsm_path, rhc_extra
    )
    _assert_log_entry(
        entries,
        content,
        "effective collector config",
        tmp_dir=expected_tmp_dir,
    )


@pytest.mark.tier1
def test_packaged_rhc_conf_uses_legacy_values_and_has_secure_metadata(
    rhc, rhc_conf_files,
):
    """
    :id: 8e1b7c4a-2d63-4f90-a5b1-c6e8d2f34719
    :title: Verify packaged rhc.conf defaults and file security
    :description:
        The installed, commented rhc.conf leaves legacy values eligible and
        compiled defaults active. Verify the packaged file's owner, mode, and
        SELinux type at its installed path.
    :tags: Tier 1
    :steps:
        1. Preserve both files for teardown, verify the installed rhc.conf
           matches the repository's shipped template, and write a hosted
           legacy rhsm.conf fixture.
        2. Check the installed file metadata and run rhc startup.
        3. Check effective legacy and compiled values.
    :expectedresults:
        1. The installed rhc.conf matches the shipped template and the legacy
           fixture is present at the standard rhsm.conf path.
        2. rhc.conf is root:root, mode 0640, and has the etc_t SELinux type
           when SELinux is enabled.
        3. Subscriptions and RPM content come from rhsm.conf; Insights and
           HTTP values use compiled defaults.
    """
    rhc_path, rhsm_path = rhc_conf_files
    assert rhc_path.read_bytes() == PACKAGED_RHC_CONF_PATH.read_bytes()
    rhsm_path.write_text(_hosted_rhsm_conf())

    metadata = rhc_path.stat()
    assert metadata.st_uid == 0
    assert metadata.st_gid == 0
    assert metadata.st_mode & 0o777 == RHC_CONF_EXPECTED_MODE
    if not is_selinux_disabled():
        assert label_type(str(rhc_path)) == RHC_CONF_SELINUX_TYPE

    result, entries, content = _run_config_startup(rhc)
    assert result.returncode == EXIT_CODE_USAGE, result.stdout + result.stderr
    expected = {
        "effective api.subscriptions": ("rhsm.conf", DEFAULT_SUBSCRIPTIONS_URI),
        "effective api.rpm-content": ("rhsm.conf", DEFAULT_RPM_CONTENT_URI),
        "effective api.insights.ingress": ("default", DEFAULT_INSIGHTS_INGRESS_URI),
        "effective api.insights.inventory": ("default", DEFAULT_INSIGHTS_INVENTORY_URI),
    }
    for message, (source, uri) in expected.items():
        _assert_log_entry(entries, content, message, source=source, uri=uri)
    _assert_log_entry(
        entries,
        content,
        "effective http timeouts",
        connect="30s",
        request="3m0s",
        idle="2m0s",
    )


@pytest.mark.tier1
@pytest.mark.parametrize(
    "ca_config, expected_ca_path",
    [
        pytest.param(
            f"repo_ca_cert = {RHSM_DIRECT_CA_PATH}\n",
            RHSM_DIRECT_CA_PATH,
            id="direct-ca-path",
        ),
        pytest.param(
            f"base_ca_dir = {RHSM_BASE_CA_DIR}\n"
            f"ca_cert_dir = %(base_ca_dir)s/ca/\n"
            f"repo_ca_cert = %(ca_cert_dir)s{SATELLITE_CA_CERT_NAME}\n",
            RHSM_INTERPOLATED_CA_PATH,
            id="nested-ca-path",
        ),
    ],
)
def test_rhsm_reader_maps_legacy_values_and_interpolates_ca_path(
    rhc, rhc_conf_files, ca_config, expected_ca_path,
):
    """
    :id: 3b6d9e20-5a74-4f81-b2c3-d7e9a1f60458
    :title: Verify rhsm.conf mapping and direct or nested CA paths
    :description:
        Load a real rhsm.conf file containing comments, proxy fields, an
        explicitly empty baseurl, literal proxy delimiters, and direct or
        nested CA paths. Verify the
        installed rhc command resolves the observable legacy values.
    :tags: Tier 1
    :steps:
        1. Write a minimal rhc.conf and a legacy rhsm.conf fixture.
        2. Run rhc startup with debug logging.
        3. Check proxy, content, and Satellite Insights values.
    :expectedresults:
        1. The files are read from their standard locations.
        2. Configuration loads without error.
        3. Legacy proxy and Satellite values resolve; the empty baseurl
           falls back to the compiled RPM content URI and credentials are
           not written to the log.
    """
    rhc_path, rhsm_path = rhc_conf_files
    rhsm_text = f"""# full-line comment
[server]
hostname = {SATELLITE_HOSTNAME}
port = 443
prefix = /subscription
insecure = 0
proxy_scheme = https
proxy_hostname = {TEST_RHSM_PROXY_HOST}
proxy_port = {TEST_RHSM_PROXY_PORT}
proxy_user = {RHSM_LITERAL_PROXY_USER}
proxy_password = {RHSM_LITERAL_PROXY_PASSWORD}
no_proxy = {RHSM_LITERAL_NO_PROXY}

[rhsm]
baseurl =
{ca_config}
"""
    entries, content = _effective_config_log_entries(
        rhc, rhc_path, rhsm_path, "", rhsm_text=rhsm_text
    )

    expected_entries = [
        ("effective proxy config", "rhsm.conf", TEST_RHSM_PROXY_URI),
        ("effective api.subscriptions", "rhsm.conf", SATELLITE_SUBSCRIPTIONS_URI),
        ("effective api.rpm-content", "default", DEFAULT_RPM_CONTENT_URI),
        ("effective api.insights.ingress", "rhsm.conf", SATELLITE_INSIGHTS_INGRESS_URI),
        ("effective api.insights.inventory", "rhsm.conf", SATELLITE_INSIGHTS_INVENTORY_URI),
    ]
    for message, source, uri in expected_entries:
        _assert_log_entry(entries, content, message, source=source, uri=uri)
    _assert_log_entry(
        entries,
        content,
        "effective api.insights.ingress",
        ca_path=expected_ca_path,
    )
    assert RHSM_LITERAL_PROXY_PASSWORD not in content


@pytest.mark.tier1
@pytest.mark.parametrize(
    "repo_ca_cert, expected_error",
    [
        pytest.param("%(missing_dir)skatello.pem", "undefined reference", id="missing-reference"),
        pytest.param("%(first)s", "interpolation cycle", id="cycle"),
    ],
)
def test_invalid_rhsm_ca_interpolation_fails_cleanly(
    rhc, rhc_conf_files, repo_ca_cert, expected_error,
):
    """
    :id: c4f7a1d3-6e20-4b95-8c2a-f1d7e9b30654
    :title: Invalid rhsm.conf CA interpolation returns a bounded error
    :description:
        Missing interpolation keys and cycles in repo_ca_cert must fail
        configuration loading without a panic, hang, or partial resolution.
    :parametrized: yes
    :tags: Tier 1
    :steps:
        1. Write an invalid interpolation fixture into rhsm.conf.
        2. Run rhc startup with debug logging.
        3. Check the actionable interpolation error.
    :expectedresults:
        1. The invalid CA reference is read from the standard file.
        2. rhc logs a configuration warning, then exits with usage status
           because the collector command has no ID.
        3. The warning names the interpolation failure and configuration key.
    """
    rhc_path, rhsm_path = rhc_conf_files
    rhc_path.write_text("[compatibility]\n")
    rhsm_path.write_text(
        f"[server]\nhostname = {SATELLITE_HOSTNAME}\n"
        "[rhsm]\nfirst = %(second)s\nsecond = %(first)s\n"
        f"repo_ca_cert = {repo_ca_cert}\n"
    )

    result, entries, content = _run_config_startup(rhc)
    combined = result.stdout + result.stderr + content
    assert result.returncode == EXIT_CODE_USAGE, combined
    assert "failed to load effective configuration" in content
    assert "rhsm.repo_ca_cert" in combined
    assert expected_error in combined
    assert not any(
        entry.get("msg", "").startswith("effective api.") for entry in entries
    )


@pytest.mark.tier1
@pytest.mark.parametrize(
    "rhsm_text",
    [
        pytest.param("[server\nhostname = broken\n", id="malformed-file"),
        pytest.param(
            f"[server]\nhostname = {SATELLITE_HOSTNAME}\n"
            "[rhsm]\nrepo_ca_cert = %(missing)s\n",
            id="reader-error",
        ),
    ],
)
def test_invalid_rhsm_conf_fails_without_partial_configuration(
    rhc, rhc_conf_files, rhsm_text,
):
    """
    :id: d5a8b2e4-7f31-4c96-9d3b-0e2f8a6c4175
    :title: Malformed rhsm.conf fails effective configuration loading
    :description:
        Malformed syntax and invalid interpolation in the real rhsm.conf path
        must return an actionable error before rhc uses partial settings.
    :parametrized: yes
    :tags: Tier 1
    :steps:
        1. Write rhc.conf and the malformed rhsm.conf fixture.
        2. Run rhc startup.
        3. Check the configuration warning identifies the failure and no
           effective endpoint logs are emitted.
    :expectedresults:
        1. Both fixtures are present at their standard paths.
        2. rhc logs a configuration warning, then exits with usage status
           because the collector command has no ID.
        3. The warning identifies rhsm.conf and no effective values are logged.
    """
    rhc_path, rhsm_path = rhc_conf_files
    rhc_path.write_text("[compatibility]\n")
    rhsm_path.write_text(rhsm_text)

    result, entries, content = _run_config_startup(rhc)
    combined = result.stdout + result.stderr + content
    assert result.returncode == EXIT_CODE_USAGE, combined
    assert "failed to load effective configuration" in content
    assert "rhsm.conf" in combined
    assert not any(
        entry.get("msg", "").startswith("effective api.") for entry in entries
    )


@pytest.mark.tier1
def test_unreadable_rhsm_conf_returns_actionable_error(rhc, rhc_conf_files):
    """
    :id: e6b9c3f5-8a42-4d07-ae4c-1f3b9d7a5268
    :title: An unreadable rhsm.conf path returns an actionable error
    :description:
        A directory at the rhsm.conf path produces a deterministic read error
        even when the integration tests run as root.
    :tags: Tier 1
    :steps:
        1. Replace rhsm.conf with a directory for the duration of the test.
        2. Run rhc startup.
        3. Check the error names rhsm.conf and no effective endpoint is logged.
    :expectedresults:
        1. The test fixture can restore the original file after the run.
        2. rhc logs the read failure, then exits with usage status because
           the collector command has no ID.
        3. No partial effective configuration is logged.
    """
    rhc_path, rhsm_path = rhc_conf_files
    rhc_path.write_text("[compatibility]\n")
    with preserve_files(RHSM_CONF_PATH):
        rhsm_path.unlink(missing_ok=True)
        rhsm_path.mkdir()

        result, entries, content = _run_config_startup(rhc)
        combined = result.stdout + result.stderr + content
        assert result.returncode == EXIT_CODE_USAGE, combined
        assert "failed to load effective configuration" in content
        assert "rhsm.conf" in combined
        assert not any(
            entry.get("msg", "").startswith("effective api.") for entry in entries
        )


@pytest.mark.tier1
def test_missing_rhsm_conf_uses_compiled_defaults(rhc, rhc_conf_files):
    """
    :id: f7c0d4a6-9b53-4e18-bf5d-2a4c8e1f6379
    :title: Missing rhsm.conf falls back to compiled defaults
    :description:
        If subscription-manager is absent, the effective resolver tolerates
        a missing rhsm.conf and uses compiled defaults.
    :tags: Tier 1
    :steps:
        1. Remove rhsm.conf temporarily and leave rhc.conf at its packaged form.
        2. Run rhc startup.
        3. Check effective API sources and URIs.
    :expectedresults:
        1. The missing file is restored by the fixture after the test.
        2. rhc loads configuration and exits with the expected usage status.
        3. Subscription, content, and Insights endpoints use compiled defaults.
    """
    rhc_path, rhsm_path = rhc_conf_files
    rhc_path.write_bytes(PACKAGED_RHC_CONF_PATH.read_bytes())
    rhsm_path.unlink(missing_ok=True)

    result, entries, content = _run_config_startup(rhc)
    assert result.returncode == EXIT_CODE_USAGE, result.stdout + result.stderr
    expected = {
        "effective api.subscriptions": DEFAULT_SUBSCRIPTIONS_URI,
        "effective api.rpm-content": DEFAULT_RPM_CONTENT_URI,
        "effective api.insights.ingress": DEFAULT_INSIGHTS_INGRESS_URI,
        "effective api.insights.inventory": DEFAULT_INSIGHTS_INVENTORY_URI,
    }
    for message, uri in expected.items():
        _assert_log_entry(entries, content, message, source="default", uri=uri)


@pytest.mark.tier1
def test_effective_configuration_uses_per_key_precedence(rhc, rhc_conf_files):
    """
    :id: a8d1e5b7-0c64-4f29-8a6e-3b5d9f2c7481
    :title: Effective configuration applies per-key precedence
    :description:
        Explicit rhc.conf proxy and subscriptions values win independently;
        an unset RPM content URI still comes from rhsm.conf.
    :tags: Tier 1
    :steps:
        1. Write conflicting proxy and subscription values to both files.
        2. Leave RPM content unset in rhc.conf and run rhc startup.
        3. Check the effective source and URI for each key.
    :expectedresults:
        1. Conflicting file values are present.
        2. Startup loads and resolves the configuration.
        3. Explicit values win per key; the unset content key uses rhsm.conf.
    """
    rhc_path, rhsm_path = rhc_conf_files
    rhc_extra = (
        f'\n[http.proxy]\nuri = "{EXPLICIT_TEST_PROXY_URI}"\n'
        f'\n[api.subscriptions]\nuri = "https://{STAGE_SUBSCRIPTION_HOSTNAME}/subscription"\n'
    )
    rhsm_text = f"""[server]
hostname = {SATELLITE_HOSTNAME}
port = 443
prefix = /subscription
proxy_hostname = {LEGACY_RHSM_PROXY_HOST}
proxy_port = {LEGACY_RHSM_PROXY_PORT}

[rhsm]
baseurl = {SATELLITE_RPM_CONTENT_URI}
ca_cert_dir = {RHSM_CA_DIR}
repo_ca_cert = %(ca_cert_dir)s{SATELLITE_CA_CERT_NAME}
"""
    entries, content = _effective_config_log_entries(
        rhc, rhc_path, rhsm_path, rhc_extra, rhsm_text=rhsm_text
    )
    expected = [
        ("effective proxy config", "rhc.conf", EXPLICIT_TEST_PROXY_URI),
        (
            "effective api.subscriptions",
            "rhc.conf",
            f"https://{STAGE_SUBSCRIPTION_HOSTNAME}/subscription",
        ),
        ("effective api.rpm-content", "rhsm.conf", SATELLITE_RPM_CONTENT_URI),
        ("effective api.insights.ingress", "rhc.conf", STAGE_INSIGHTS_INGRESS_URI),
    ]
    for message, source, uri in expected:
        _assert_log_entry(entries, content, message, source=source, uri=uri)


@pytest.mark.tier1
def test_disabled_legacy_compatibility_skips_rhsm_conf(rhc, rhc_conf_files):
    """
    :id: b9e2f6c8-1d75-403a-9b7f-4c6e0a3d8592
    :title: Disabled compatibility ignores malformed rhsm.conf
    :description:
        With legacy interpretation explicitly disabled, rhc must not read
        rhsm.conf and unset values must resolve from compiled defaults.
    :tags: Tier 1
    :steps:
        1. Set interpret-legacy-configurations to false and write invalid INI.
        2. Run rhc startup.
        3. Check startup succeeds and default values are logged.
    :expectedresults:
        1. The compatibility switch and malformed legacy file are present.
        2. rhc exits only because the collector command lacks its ID.
        3. API settings use compiled defaults without an rhsm.conf parse error.
    """
    rhc_path, rhsm_path = rhc_conf_files
    rhc_path.write_text(
        "[compatibility]\ninterpret-legacy-configurations = false\n"
    )
    rhsm_path.write_text("[server\nhostname = malformed\n")

    result, entries, content = _run_config_startup(rhc)
    assert result.returncode == EXIT_CODE_USAGE, result.stdout + result.stderr
    _assert_log_entry(
        entries,
        content,
        "effective api.subscriptions",
        source="default",
        uri=DEFAULT_SUBSCRIPTIONS_URI,
    )


@pytest.mark.tier1
def test_explicit_empty_proxy_does_not_fall_through_to_legacy_proxy(rhc, rhc_conf_files):
    """
    :id: c0f3a7d9-2e86-414b-ac80-5d7f1b4e9603
    :title: Explicit empty proxy URI overrides legacy proxy configuration
    :description:
        An explicit empty proxy URI opts out of a proxy inherited from
        rhsm.conf and retains rhc.conf as the value source.
    :tags: Tier 1
    :steps:
        1. Configure a proxy and credentials in rhsm.conf.
        2. Set http.proxy.uri to an explicit empty string in rhc.conf.
        3. Run rhc startup and inspect the effective proxy entry.
    :expectedresults:
        1. The legacy proxy is available as a fallback.
        2. The empty string remains an explicit value.
        3. The effective proxy URI is empty and its source is rhc.conf.
    """
    rhc_path, rhsm_path = rhc_conf_files
    rhsm_text = f"""[server]
hostname = {HOSTED_SUBSCRIPTION_HOSTNAME}
proxy_hostname = {LEGACY_RHSM_PROXY_HOST}
proxy_port = {LEGACY_RHSM_PROXY_PORT}
proxy_user = {LEGACY_RHSM_PROXY_USERNAME}
proxy_password = {LEGACY_RHSM_PROXY_PASSWORD}
"""
    entries, content = _effective_config_log_entries(
        rhc, rhc_path, rhsm_path,
        '\n[http.proxy]\nuri = ""\n',
        rhsm_text=rhsm_text,
    )
    _assert_log_entry(
        entries, content, "effective proxy config", source="rhc.conf", uri=""
    )


@pytest.mark.tier1
def test_insights_client_conf_does_not_affect_effective_configuration(
    rhc, rhc_conf_files,
):
    """
    :id: d1a4b8e0-3f97-425c-bd91-6e802f5a0714
    :title: insights-client.conf does not affect rhc configuration
    :description:
        Conflicting insights-client settings must not override rhc.conf,
        eligible rhsm.conf values, or compiled defaults.
    :tags: Tier 1
    :steps:
        1. Write conflicting values to insights-client.conf and rhsm.conf.
        2. Run rhc startup with rhc.conf values unset.
        3. Check effective proxy and endpoint sources.
    :expectedresults:
        1. All three files contain distinguishable values.
        2. rhc loads configuration successfully.
        3. Effective values come from rhsm.conf or compiled defaults only.
    """
    rhc_path, rhsm_path = rhc_conf_files
    Path(INSIGHTS_CLIENT_CONF_PATH).parent.mkdir(parents=True, exist_ok=True)
    Path(INSIGHTS_CLIENT_CONF_PATH).write_text(
        "[insights-client]\n"
        "base_url = https://insights-client.invalid/api\n"
        "proxy = http://insights-proxy.invalid:8888\n"
    )
    rhsm_text = f"""[server]
hostname = {HOSTED_SUBSCRIPTION_HOSTNAME}
proxy_hostname = {LEGACY_RHSM_PROXY_HOST}
proxy_port = {LEGACY_RHSM_PROXY_PORT}

[rhsm]
baseurl = https://cdn.redhat.com
"""
    entries, content = _effective_config_log_entries(
        rhc, rhc_path, rhsm_path, "", rhsm_text=rhsm_text
    )
    _assert_log_entry(
        entries,
        content,
        "effective proxy config",
        source="rhsm.conf",
        uri=LEGACY_RHSM_PROXY_URI,
    )
    _assert_log_entry(
        entries,
        content,
        "effective api.rpm-content",
        source="rhsm.conf",
        uri=DEFAULT_RPM_CONTENT_URI,
    )
    _assert_log_entry(
        entries,
        content,
        "effective api.insights.ingress",
        source="default",
        uri=DEFAULT_INSIGHTS_INGRESS_URI,
    )
    _assert_log_entry(
        entries,
        content,
        "effective api.insights.inventory",
        source="default",
        uri=DEFAULT_INSIGHTS_INVENTORY_URI,
    )


@pytest.mark.tier1
def test_read_only_startup_leaves_rhsm_conf_unchanged(rhc, rhc_conf_files):
    """
    :id: e2b5c9f1-4a08-436d-8e02-7f913b6a1825
    :title: Read-only rhc startup does not write rhsm.conf
    :description:
        Loading and logging effective configuration is read-only even when
        legacy compatibility supplies effective values.
    :tags: Tier 1
    :steps:
        1. Write representative rhc.conf and rhsm.conf values.
        2. Save rhsm.conf bytes and run an incomplete collector command.
        3. Compare the file after rhc exits.
    :expectedresults:
        1. Legacy and explicit configuration values are present.
        2. rhc loads configuration and exits with usage status.
        3. rhsm.conf is byte-for-byte unchanged.
    """
    rhc_path, rhsm_path = rhc_conf_files
    rhc_path.write_text("[compatibility]\n")
    rhsm_path.write_text(_hosted_rhsm_conf())
    before = rhsm_path.read_bytes()

    result, _, content = _run_config_startup(rhc)

    assert result.returncode == EXIT_CODE_USAGE, result.stdout + result.stderr
    assert rhsm_path.read_bytes() == before, content
