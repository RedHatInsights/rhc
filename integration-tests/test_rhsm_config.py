"""
:casecomponent: rhc
:requirement: RHSS-291300
:subsystemteam: rhel-sst-csi-client-tools
:caseautomation: Automated
:upstream: Yes

Integration tests for writing explicit rhc.conf keys into rhsm.conf.
"""

import configparser
import contextlib
import json
import subprocess
from pathlib import Path

import pytest

from utils import allow_proxy_port_for_selinux, prepare_args_for_connect
from utils.config_fixtures import read_config_fixture
from utils.config_files import preserve_files
from utils.logs import new_log_content
from utils.constants import (
    CONNECT_FEATURES_PREFS_PATH,
    EXIT_CODE_SOFTWARE,
    INVALID_PROXY_PASSWORD,
    INVALID_PROXY_URI,
    INVALID_PROXY_USERNAME,
    LEGACY_RHSM_NO_PROXY,
    LEGACY_RHSM_PROXY_HOST,
    LEGACY_RHSM_PROXY_PASSWORD,
    LEGACY_RHSM_PROXY_PORT,
    LEGACY_RHSM_PROXY_USERNAME,
    LOG_FILE_PATH,
    PACKAGED_RHC_CONF_PATH,
    RHC_CONF_PATH,
    RHSM_CONF_PATH,
    RPM_CONTENT_CA_SENTINEL_PATH,
    SATELLITE_CA_DIR,
    SATELLITE_CA_PATH,
    SATELLITE_HOSTNAME,
    SATELLITE_RPM_CONTENT_URI,
    SATELLITE_SUBSCRIPTIONS_URI,
    TEST_PROXY_HOST,
    TEST_PROXY_NO_PROXY,
    TEST_PROXY_PASSWORD,
    TEST_PROXY_PORT,
    TEST_PROXY_URI,
    TEST_PROXY_USERNAME,
    UNRESOLVABLE_LEGACY_PROXY_HOST,
)

RHC_CONF = Path(RHC_CONF_PATH)
RHSM_CONF = Path(RHSM_CONF_PATH)
PREFS = Path(CONNECT_FEATURES_PREFS_PATH)


def _rhsm_value(section, option):
    parser = configparser.ConfigParser(interpolation=None)
    parser.read(RHSM_CONF)
    if not parser.has_option(section, option):
        return None
    return parser.get(section, option).strip().strip('"')


@pytest.fixture
def restored_rhc_configuration():
    """Put rhc.conf, rhsm.conf, and the feature preference cache back."""
    with preserve_files(RHSM_CONF, RHC_CONF, PREFS):
        yield


def _disconnect(rhc):
    with contextlib.suppress(Exception):
        rhc.disconnect()
    assert not rhc.is_registered


@pytest.mark.tier1
def test_commented_rhc_conf_leaves_rhsm_conf_unchanged(rhc, restored_rhc_configuration):
    """
    :id: 7c1a9e24-6b0d-4f3a-9c55-2a6e8d0b1f40
    :title: A commented rhc.conf does not change rhsm.conf
    :description:
        ``rhc configure features enable`` on an unregistered system reads
        rhc.conf. When every registration and proxy key is commented, it
        makes no Config.Set calls.
    :tags: Tier 1
    :steps:
        1. Disconnect.
        2. Temporarily replace the standard rhc.conf with the repository's
           shipped, fully commented data/config/rhc.conf template.
        3. Run ``rhc configure features enable content``.
    :expectedresults:
        1. The system is not registered.
        2. rhc.conf contains the shipped template during the test; the fixture
           restores its original contents at teardown.
        3. The command succeeds and rhsm.conf is byte-for-byte unchanged.
    """
    _disconnect(rhc)
    RHC_CONF.parent.mkdir(parents=True, exist_ok=True)
    RHC_CONF.write_text(PACKAGED_RHC_CONF_PATH.read_text())
    before = RHSM_CONF.read_bytes()

    res = rhc.run("configure", "features", "enable", "content", check=False)

    assert res.returncode == 0, (res.stdout, res.stderr)
    assert RHSM_CONF.read_bytes() == before
    assert not rhc.is_registered


@pytest.mark.tier1
def test_features_enable_writes_satellite_registration_target(rhc, restored_rhc_configuration):
    """
    :id: 4e8b2c71-1d5a-4a9e-8f66-0c3b7a9d2e18
    :title: features enable writes the explicit Satellite registration target
    :description:
        On an unregistered system, an explicit ``[api.subscriptions]`` uri
        and ca-path are written to rhsm.conf. Keys that rhc.conf does not
        set, including server.insecure and rhsm.baseurl, stay as they were.
    :tags: Tier 1
    :steps:
        1. Disconnect and record server.insecure, server.proxy_hostname, and
           rhsm.baseurl.
        2. Write a Satellite ``[api.subscriptions]`` block to rhc.conf and
           ensure the ca-path file exists (rhc validates it before writing).
        3. Run ``rhc configure features enable content``.
    :expectedresults:
        1. The system is not registered.
        2. rhc.conf contains only the Satellite uri and ca-path.
        3. server.hostname, server.port, server.prefix, rhsm.repo_ca_cert, and
           rhsm.ca_cert_dir match that block. server.insecure,
           server.proxy_hostname, and rhsm.baseurl are unchanged, and the
           system is still not registered.
    """
    _disconnect(rhc)
    insecure = _rhsm_value("server", "insecure")
    proxy_hostname = _rhsm_value("server", "proxy_hostname")
    baseurl = _rhsm_value("rhsm", "baseurl")
    RHC_CONF.parent.mkdir(parents=True, exist_ok=True)
    RHC_CONF.write_text(
        read_config_fixture(
            "satellite.rhc.conf",
            SATELLITE_SUBSCRIPTIONS_URI=SATELLITE_SUBSCRIPTIONS_URI,
            SATELLITE_CA_PATH=SATELLITE_CA_PATH,
        )
    )
    # rhc validates that an explicit ca-path exists before writing it, so the
    # CA file has to be present for the translation to succeed.
    ca_existed = SATELLITE_CA_PATH.exists()
    if not ca_existed:
        SATELLITE_CA_PATH.parent.mkdir(parents=True, exist_ok=True)
        SATELLITE_CA_PATH.write_bytes(b"test CA")

    try:
        res = rhc.run("configure", "features", "enable", "content", check=False)
    finally:
        if not ca_existed:
            SATELLITE_CA_PATH.unlink(missing_ok=True)

    assert res.returncode == 0, (res.stdout, res.stderr)
    assert _rhsm_value("server", "hostname") == SATELLITE_HOSTNAME
    assert _rhsm_value("server", "port") == "443"
    assert _rhsm_value("server", "prefix") == "/subscription"
    assert _rhsm_value("rhsm", "repo_ca_cert") == str(SATELLITE_CA_PATH)
    # The CA's directory is also written so the registration connection trusts it.
    assert _rhsm_value("rhsm", "ca_cert_dir") == SATELLITE_CA_DIR
    assert _rhsm_value("server", "insecure") == insecure
    assert _rhsm_value("server", "proxy_hostname") == proxy_hostname
    assert _rhsm_value("rhsm", "baseurl") == baseurl
    assert not rhc.is_registered


@pytest.mark.tier1
def test_connect_invalid_subscriptions_uri_does_not_register(rhc, restored_rhc_configuration):
    """
    :id: 9a0d6f33-c4e2-4b71-a158-6d2e0c8b4f77
    :title: An unusable subscriptions URI fails connect before Register
    :description:
        ``rhc connect`` rejects an explicit http subscriptions URI before
        it calls Config.Set or Register, and leaves rhsm.conf unchanged.
    :tags: Tier 1
    :steps:
        1. Disconnect.
        2. Write ``uri = "http://satellite.example.com/subscription"``.
        3. Run ``rhc connect`` with an activation key.
    :expectedresults:
        1. The system is not registered.
        2. rhc.conf contains the http URI.
        3. The command fails, rhsm.conf is unchanged, and the system is
           still not registered.
    """
    _disconnect(rhc)
    before = RHSM_CONF.read_bytes()
    RHC_CONF.parent.mkdir(parents=True, exist_ok=True)
    RHC_CONF.write_text(
        read_config_fixture(
            "invalid-subscriptions.rhc.conf",
            SATELLITE_HOSTNAME=SATELLITE_HOSTNAME,
        )
    )

    res = rhc.run(
        "connect",
        "--organization",
        "unused",
        "--activation-key",
        "unused",
        check=False,
    )

    combined = res.stdout + res.stderr
    assert res.returncode != 0, combined
    assert "api.subscriptions.uri" in combined
    assert RHSM_CONF.read_bytes() == before
    assert not rhc.is_registered


@pytest.mark.tier1
def test_connect_writes_registration_target_before_register(
    external_candlepin, subman, rhc, test_config, restored_rhc_configuration
):
    """
    :id: f3b91c06-8e47-4a2d-b7c5-1d0e6a4f8b22
    :title: connect writes the registration target before Register
    :description:
        ``rhc connect`` writes an explicit ``[api.subscriptions]`` uri into
        rhsm.conf and then registers. The server hostname is first set to a
        name that cannot register. A valid activation key succeeds only when
        that write happens before Register.
    :tags: Tier 1
    :steps:
        1. Disconnect and set server.hostname to a name that cannot register.
        2. Write the external Candlepin subscriptions URI to rhc.conf.
        3. Run ``rhc connect`` with a valid activation key.
    :expectedresults:
        1. The system is not registered and server.hostname is the invalid name.
        2. rhc.conf contains the Candlepin URI.
        3. The command succeeds, the system is registered, and
           server.hostname, server.port, and server.prefix match that URI.
    """
    _disconnect(rhc)
    invalid_hostname = "invalid-before-rhc-connect.example"
    subman.config(server_hostname=invalid_hostname)
    assert _rhsm_value("server", "hostname") == invalid_hostname

    host = test_config.get("candlepin.host")
    port = test_config.get("candlepin.port")
    prefix = str(test_config.get("candlepin.prefix"))
    if not prefix.startswith("/"):
        prefix = "/" + prefix
    RHC_CONF.parent.mkdir(parents=True, exist_ok=True)
    RHC_CONF.write_text(
        "\n".join(
            [
                "[api.subscriptions]",
                f'uri = "https://{host}:{port}{prefix}"',
                "",
            ]
        )
    )

    try:
        res = rhc.run(
            "connect",
            *prepare_args_for_connect(test_config, auth="activation-key"),
            check=False,
        )

        assert res.returncode == 0, (res.stdout, res.stderr)
        assert rhc.is_registered
        assert _rhsm_value("server", "hostname") == host
        assert _rhsm_value("server", "port") == str(port)
        assert _rhsm_value("server", "prefix") == prefix
    finally:
        _disconnect(rhc)


@pytest.mark.tier1
@pytest.mark.parametrize(
    "auth_proxy",
    [
        pytest.param(False, id="unauthenticated"),
        pytest.param(True, id="authenticated"),
    ],
)
def test_connect_uses_proxy_from_rhc_conf(
    external_candlepin,
    subman,
    rhc,
    test_config,
    restored_rhc_configuration,
    auth_proxy,
):
    """
    :id: 2a7c5e91-4b36-4d8f-9c12-7e5a3b0d6f84
    :title: connect uses authenticated and unauthenticated rhc.conf proxies
    :description:
        Verify that ``rhc connect`` writes a proxy configured in rhc.conf to
        rhsm.conf before registering, for both proxy modes. Successful
        registration confirms the Candlepin request can use those settings.
    :parametrized: yes
    :tags: Tier 1
    :steps:
        1. Disconnect and configure an unusable legacy proxy in rhsm.conf.
        2. Write the Candlepin target and proxy fields to rhc.conf.
        3. Run ``rhc connect`` with a valid activation key.
    :expectedresults:
        1. The system is unregistered and the legacy proxy cannot serve Candlepin.
        2. rhc.conf contains proxy credentials only in their dedicated fields.
        3. Connect succeeds, RHSM contains the selected proxy settings, and the
           system is registered.
    """
    _disconnect(rhc)
    subman.config(
        server_proxy_scheme="http",
        server_proxy_hostname=LEGACY_RHSM_PROXY_HOST,
        server_proxy_port=LEGACY_RHSM_PROXY_PORT,
        server_proxy_user="",
        server_proxy_password="",
        server_no_proxy="",
    )
    assert _rhsm_value("server", "proxy_hostname") == LEGACY_RHSM_PROXY_HOST
    assert _rhsm_value("server", "proxy_port") == LEGACY_RHSM_PROXY_PORT

    if auth_proxy:
        proxy_host = test_config.get("auth_proxy.host")
        proxy_port = str(test_config.get("auth_proxy.port"))
        proxy_user = test_config.get("auth_proxy.username")
        proxy_password = test_config.get("auth_proxy.password")
    else:
        proxy_host = test_config.get("noauth_proxy.host")
        proxy_port = str(test_config.get("noauth_proxy.port"))
        proxy_user = ""
        proxy_password = ""

    candlepin_host = test_config.get("candlepin.host")
    candlepin_port = str(test_config.get("candlepin.port"))
    candlepin_prefix = str(test_config.get("candlepin.prefix"))
    if candlepin_prefix and not candlepin_prefix.startswith("/"):
        candlepin_prefix = "/" + candlepin_prefix

    with allow_proxy_port_for_selinux(proxy_port):
        RHC_CONF.parent.mkdir(parents=True, exist_ok=True)
        RHC_CONF.write_text(
            "\n".join(
                [
                    "[api.subscriptions]",
                    "uri = "
                    + json.dumps(
                        f"https://{candlepin_host}:{candlepin_port}{candlepin_prefix}"
                    ),
                    "",
                    "[http.proxy]",
                    "uri = " + json.dumps(f"http://{proxy_host}:{proxy_port}"),
                    "user = " + json.dumps(str(proxy_user)),
                    "password = " + json.dumps(str(proxy_password)),
                    'no-proxy = ""',
                    "",
                ]
            )
        )

        try:
            result = rhc.run(
                "connect",
                *prepare_args_for_connect(test_config, auth="activation-key"),
                check=False,
            )

            combined = result.stdout + result.stderr
            assert result.returncode == 0, combined
            assert rhc.is_registered
            assert _rhsm_value("server", "proxy_scheme") == "http"
            assert _rhsm_value("server", "proxy_hostname") == proxy_host
            assert _rhsm_value("server", "proxy_port") == proxy_port
            assert (_rhsm_value("server", "proxy_user") or "") == str(proxy_user)
            assert (_rhsm_value("server", "proxy_password") or "") == str(
                proxy_password
            )
            assert (_rhsm_value("server", "no_proxy") or "") == ""
            if auth_proxy:
                assert str(proxy_user) not in combined
                assert str(proxy_password) not in combined
        finally:
            _disconnect(rhc)


@pytest.mark.tier1
def test_features_enable_empty_proxy_clears_inherited_rhsm_proxy(
    rhc, subman, restored_rhc_configuration,
):
    """
    :id: 5d8a2c71-3f46-4b9e-a105-6c7d2f8e4930
    :title: An empty rhc.conf proxy clears inherited RHSM proxy settings
    :description:
        Verify write-back of an explicit empty proxy URI clears the legacy
        scheme, endpoint, credentials, and no-proxy fields in rhsm.conf.
    :tags: Tier 1
    :steps:
        1. Disconnect and seed rhsm.conf with distinctive legacy proxy values.
        2. Write an explicit empty ``http.proxy.uri`` in rhc.conf.
        3. Run ``rhc configure features enable content``.
    :expectedresults:
        1. rhsm.conf contains the legacy proxy values.
        2. rhc.conf explicitly opts out of proxy use.
        3. The command succeeds, proxy fields are cleared (with scheme reset
           to http), and the system remains unregistered.
    """
    _disconnect(rhc)
    subman.config(
        server_proxy_scheme="https",
        server_proxy_hostname=LEGACY_RHSM_PROXY_HOST,
        server_proxy_port=LEGACY_RHSM_PROXY_PORT,
        server_proxy_user=LEGACY_RHSM_PROXY_USERNAME,
        server_proxy_password=LEGACY_RHSM_PROXY_PASSWORD,
        server_no_proxy=LEGACY_RHSM_NO_PROXY,
    )
    expected_legacy_proxy = {
        "proxy_scheme": "https",
        "proxy_hostname": LEGACY_RHSM_PROXY_HOST,
        "proxy_port": LEGACY_RHSM_PROXY_PORT,
        "proxy_user": LEGACY_RHSM_PROXY_USERNAME,
        "proxy_password": LEGACY_RHSM_PROXY_PASSWORD,
        "no_proxy": LEGACY_RHSM_NO_PROXY,
    }
    for key, expected in expected_legacy_proxy.items():
        assert _rhsm_value("server", key) == expected

    RHC_CONF.parent.mkdir(parents=True, exist_ok=True)
    RHC_CONF.write_text(read_config_fixture("empty-proxy.rhc.conf"))

    result = rhc.run("configure", "features", "enable", "content", check=False)

    assert result.returncode == 0, (result.stdout, result.stderr)
    assert _rhsm_value("server", "proxy_scheme") == "http"
    for key in (
        "proxy_hostname",
        "proxy_port",
        "proxy_user",
        "proxy_password",
        "no_proxy",
    ):
        assert _rhsm_value("server", key) in (None, "")
    assert not rhc.is_registered


@pytest.mark.tier1
def test_connect_invalid_proxy_uri_does_not_write_or_leak_credentials(
    rhc, restored_rhc_configuration,
):
    """
    :id: 8c3f1a72-5e49-4d06-b217-9a6c3f0e5d81
    :title: Invalid proxy URI fails before RHSM write-back without credential leaks
    :description:
        A malformed proxy port must produce an actionable error before
        rhsm.conf changes. Proxy user and password values in rhc.conf must not
        appear in the command output or new rhc log entries.
    :tags: Tier 1
    :steps:
        1. Disconnect and record rhsm.conf and the current rhc log.
        2. Write a malformed proxy URI and sentinel credentials to rhc.conf.
        3. Run ``rhc connect`` with an activation key.
    :expectedresults:
        1. The system is unregistered and original RHSM settings are captured.
        2. The invalid proxy settings are present in rhc.conf.
        3. Connect fails with an ``http.proxy.uri`` diagnostic, rhsm.conf is
           unchanged, and neither sentinel credential is logged.
    """
    _disconnect(rhc)
    original_rhsm = RHSM_CONF.read_bytes()
    log_path = Path(LOG_FILE_PATH)
    previous_log = log_path.read_bytes() if log_path.exists() else b""
    RHC_CONF.parent.mkdir(parents=True, exist_ok=True)
    RHC_CONF.write_text(
        read_config_fixture(
            "invalid-proxy.rhc.conf",
            INVALID_PROXY_URI=INVALID_PROXY_URI,
            INVALID_PROXY_USERNAME=INVALID_PROXY_USERNAME,
            INVALID_PROXY_PASSWORD=INVALID_PROXY_PASSWORD,
        )
    )

    result = rhc.run(
        "connect",
        "--organization",
        "unused",
        "--activation-key",
        "unused",
        check=False,
    )

    new_log = new_log_content(log_path, previous_log)
    combined = result.stdout + result.stderr + new_log
    assert result.returncode != 0, combined
    assert "http.proxy.uri" in combined
    assert RHSM_CONF.read_bytes() == original_rhsm
    assert INVALID_PROXY_USERNAME not in combined
    assert INVALID_PROXY_PASSWORD not in combined
    assert not rhc.is_registered


@pytest.mark.tier1
def test_features_enable_invalid_subscriptions_uri_fails(rhc, restored_rhc_configuration):
    """
    :id: b2e7c814-5f0a-4d93-9e21-7c4a1b6d8e05
    :title: features enable fails before Config.Set when the URI is unusable
    :description:
        ``rhc configure features enable`` on an unregistered system returns
        a software error for an explicit http subscriptions URI and does
        not change rhsm.conf.
    :tags: Tier 1
    :steps:
        1. Disconnect.
        2. Write ``uri = "http://satellite.example.com/subscription"``.
        3. Run ``rhc configure features enable content``.
    :expectedresults:
        1. The system is not registered.
        2. rhc.conf contains the http URI.
        3. The command exits 70, rhsm.conf is unchanged, and the system
           is still not registered.
    """
    _disconnect(rhc)
    before = RHSM_CONF.read_bytes()
    RHC_CONF.parent.mkdir(parents=True, exist_ok=True)
    RHC_CONF.write_text(
        read_config_fixture(
            "invalid-subscriptions.rhc.conf",
            SATELLITE_HOSTNAME=SATELLITE_HOSTNAME,
        )
    )

    res = rhc.run("configure", "features", "enable", "content", check=False)

    assert res.returncode == EXIT_CODE_SOFTWARE, (res.stdout, res.stderr)
    assert RHSM_CONF.read_bytes() == before
    assert not rhc.is_registered


@pytest.mark.tier1
def test_features_enable_writes_rpm_content_baseurl(rhc, restored_rhc_configuration):
    """
    :id: 3f6a1c90-8d24-4e17-b5a2-9c0e7d4f18ab
    :title: features enable writes an explicit RPM content URI to rhsm.baseurl
    :description:
        On an unregistered system, an explicit ``[api.rpm-content]`` uri is
        written to rhsm.baseurl. tls-verify and ca-path in that section are
        not written: server.insecure and rhsm.repo_ca_cert belong to
        ``[api.subscriptions]``.
    :tags: Tier 1
    :steps:
        1. Disconnect and record server.hostname, server.insecure, and
           rhsm.repo_ca_cert.
        2. Write an ``[api.rpm-content]`` block with a uri, tls-verify, and
           ca-path.
        3. Run ``rhc configure features enable content``.
    :expectedresults:
        1. The system is not registered.
        2. rhc.conf contains only the RPM content block.
        3. rhsm.baseurl matches the uri. server.hostname, server.insecure,
           and rhsm.repo_ca_cert are unchanged, and the system is still
           not registered.
    """
    _disconnect(rhc)
    hostname = _rhsm_value("server", "hostname")
    insecure = _rhsm_value("server", "insecure")
    repo_ca_cert = _rhsm_value("rhsm", "repo_ca_cert")
    RHC_CONF.parent.mkdir(parents=True, exist_ok=True)
    RHC_CONF.write_text(
        read_config_fixture(
            "rpm-content.rhc.conf",
            SATELLITE_RPM_CONTENT_URI=SATELLITE_RPM_CONTENT_URI,
            SATELLITE_CA_PATH=SATELLITE_CA_PATH,
        )
    )

    res = rhc.run("configure", "features", "enable", "content", check=False)

    assert res.returncode == 0, (res.stdout, res.stderr)
    assert _rhsm_value("rhsm", "baseurl") == SATELLITE_RPM_CONTENT_URI
    assert _rhsm_value("server", "hostname") == hostname
    assert _rhsm_value("server", "insecure") == insecure
    assert _rhsm_value("rhsm", "repo_ca_cert") == repo_ca_cert
    assert not rhc.is_registered


@pytest.mark.tier1
@pytest.mark.parametrize(
    "tls_verify, expected_insecure",
    [
        pytest.param(True, "0", id="verified-tls"),
        pytest.param(False, "1", id="insecure-tls"),
    ],
)
def test_features_enable_writes_explicit_subscription_and_proxy_settings(
    rhc, restored_rhc_configuration, tls_verify, expected_insecure,
):
    """
    :id: f3c6d0a2-5b19-4e73-8c04-1a6d9f2b7485
    :title: features enable writes explicit subscription and proxy settings
    :description:
        Verify subscription URI, CA, TLS, RPM content URI, and each explicit
        proxy field are written to their subscription-manager locations. The
        current implementation maps RPM content URI only; its TLS and CA
        fields must not overwrite subscription settings.
    :tags: Tier 1
    :steps:
        1. Disconnect and record unrelated rhsm.conf values.
        2. Configure explicit subscription, RPM content, and proxy fields.
        3. Run ``rhc configure features enable content``.
    :expectedresults:
        1. The system is unregistered and a valid subscription CA is present.
        2. rhc.conf contains all explicit values.
        3. URI fields, TLS inversion, and proxy fields are written; RPM
           content TLS and CA do not replace subscription TLS or CA.
    """
    _disconnect(rhc)
    RHC_CONF.parent.mkdir(parents=True, exist_ok=True)
    RHC_CONF.write_text(
        f"""[api.subscriptions]
uri = "{SATELLITE_SUBSCRIPTIONS_URI}"
ca-path = "{SATELLITE_CA_PATH}"
tls-verify = {str(tls_verify).lower()}

[api.rpm-content]
uri = "{SATELLITE_RPM_CONTENT_URI}"
tls-verify = false
ca-path = "{RPM_CONTENT_CA_SENTINEL_PATH}"

[http.proxy]
uri = "{TEST_PROXY_URI}"
user = "{TEST_PROXY_USERNAME}"
password = "{TEST_PROXY_PASSWORD}"
no-proxy = "{TEST_PROXY_NO_PROXY}"
"""
    )
    ca_existed = SATELLITE_CA_PATH.exists()
    if not ca_existed:
        SATELLITE_CA_PATH.parent.mkdir(parents=True, exist_ok=True)
        SATELLITE_CA_PATH.write_bytes(b"test CA")

    try:
        result = rhc.run("configure", "features", "enable", "content", check=False)
    finally:
        if not ca_existed:
            SATELLITE_CA_PATH.unlink(missing_ok=True)

    assert result.returncode == 0, (result.stdout, result.stderr)
    assert _rhsm_value("server", "hostname") == SATELLITE_HOSTNAME
    assert _rhsm_value("server", "port") == "443"
    assert _rhsm_value("server", "prefix") == "/subscription"
    assert _rhsm_value("server", "insecure") == expected_insecure
    assert _rhsm_value("rhsm", "repo_ca_cert") == str(SATELLITE_CA_PATH)
    assert _rhsm_value("rhsm", "ca_cert_dir") == SATELLITE_CA_DIR
    assert _rhsm_value("rhsm", "baseurl") == SATELLITE_RPM_CONTENT_URI
    assert _rhsm_value("server", "proxy_scheme") == "https"
    assert _rhsm_value("server", "proxy_hostname") == TEST_PROXY_HOST
    assert _rhsm_value("server", "proxy_port") == TEST_PROXY_PORT
    assert _rhsm_value("server", "proxy_user") == TEST_PROXY_USERNAME
    assert _rhsm_value("server", "proxy_password") == TEST_PROXY_PASSWORD
    assert _rhsm_value("server", "no_proxy") == TEST_PROXY_NO_PROXY
    assert not rhc.is_registered


@pytest.mark.tier1
@pytest.mark.parametrize("trigger", ["features-enable", "connect"])
def test_legacy_and_default_values_are_not_written_back(
    rhc, subman, trigger, restored_rhc_configuration,
):
    """
    :id: a4d7e1b3-6c20-4f85-9d3a-2b7e0c4f9618
    :title: Legacy and default values are not written back
    :description:
        Values available only from rhsm.conf or compiled defaults are fallback
        inputs. Neither write-triggering command may write those values back
        unless rhc.conf explicitly sets them.
    :parametrized: yes
    :tags: Tier 1
    :steps:
        1. Disconnect, set distinctive legacy values, and copy the shipped
           rhc.conf template with mapped values commented out to the standard
           path.
        2. Run the selected write-triggering command.
        3. Compare rhsm.conf with its pre-command bytes.
    :expectedresults:
        1. The effective configuration has legacy values but no explicit
           mapped rhc.conf values.
        2. The command completes or fails only during registration.
        3. No fallback value is written and the system remains unregistered.
    """
    _disconnect(rhc)
    subman.config(
        server_hostname="legacy-only.example.invalid",
        rhsm_baseurl="https://legacy-content.example.invalid/repo",
        server_proxy_hostname=UNRESOLVABLE_LEGACY_PROXY_HOST,
        server_proxy_port=LEGACY_RHSM_PROXY_PORT,
    )
    RHC_CONF.parent.mkdir(parents=True, exist_ok=True)
    RHC_CONF.write_text(PACKAGED_RHC_CONF_PATH.read_text())
    before = RHSM_CONF.read_bytes()

    if trigger == "features-enable":
        result = rhc.run("configure", "features", "enable", "content", check=False)
        assert result.returncode == 0, (result.stdout, result.stderr)
    else:
        result = rhc.run(
            "connect",
            "--organization",
            "unused",
            "--activation-key",
            "unused",
            check=False,
        )
        combined = result.stdout + result.stderr
        assert result.returncode != 0, combined
        assert "The following errors were encountered during connect:" in combined
        assert (
            "cannot connect to Red Hat Subscription Management: registering with RHSM:"
            in combined
        )
        assert (
            f"Proxy error at {UNRESOLVABLE_LEGACY_PROXY_HOST}:{LEGACY_RHSM_PROXY_PORT}:"
            in combined
        )

    assert RHSM_CONF.read_bytes() == before
    assert not rhc.is_registered


@pytest.mark.tier2
def test_features_enable_write_failure_preserves_rhsm_conf(
    rhc, restored_rhc_configuration,
):
    """
    :id: b5e8f2c4-7d31-4096-ae4c-3b8f1d6a2759
    :title: Failed rhsm.conf update preserves the original file
    :description:
        Mark rhsm.conf immutable to force subscription-manager's write to
        fail. rhc must return an actionable error, keep the original bytes,
        and avoid proceeding to registration.
    :tags: Tier 2
    :steps:
        1. Disconnect and configure an explicit subscriptions URI.
        2. Mark rhsm.conf immutable and run features enable.
        3. Clear the immutable flag and check the error and original file.
    :expectedresults:
        1. The test has a valid rhsm.conf and explicit write-back setting.
        2. The write fails before registration.
        3. rhc reports a write error, the file is unchanged, and the system
           remains unregistered.
    """
    _disconnect(rhc)
    RHC_CONF.parent.mkdir(parents=True, exist_ok=True)
    RHC_CONF.write_text(
        f"[api.subscriptions]\nuri = \"{SATELLITE_SUBSCRIPTIONS_URI}\"\n"
    )
    original = RHSM_CONF.read_bytes()
    try:
        immutable = subprocess.run(
            ["chattr", "+i", str(RHSM_CONF)],
            capture_output=True,
            text=True,
            check=False,
        )
    except FileNotFoundError:
        pytest.skip("chattr is unavailable")
    if immutable.returncode != 0:
        pytest.skip(f"filesystem cannot set immutable flag: {immutable.stderr.strip()}")

    try:
        result = rhc.run("configure", "features", "enable", "content", check=False)
    finally:
        cleared = subprocess.run(
            ["chattr", "-i", str(RHSM_CONF)],
            capture_output=True,
            text=True,
            check=False,
        )
        assert cleared.returncode == 0, cleared.stderr

    combined = result.stdout + result.stderr
    assert result.returncode == EXIT_CODE_SOFTWARE, combined
    assert "rhsm.conf" in combined
    assert RHSM_CONF.read_bytes() == original
    assert not rhc.is_registered


@pytest.mark.tier1
def test_features_enable_invalid_rpm_content_uri_fails(rhc, restored_rhc_configuration):
    """
    :id: 6d1b8e45-2a73-4c09-8f16-5e9a0b3c7d22
    :title: features enable fails before Config.Set when the RPM content URI is unusable
    :description:
        ``rhc configure features enable`` on an unregistered system returns
        a software error for an explicit RPM content URI with no scheme and
        does not change rhsm.conf.
    :tags: Tier 1
    :steps:
        1. Disconnect.
        2. Write ``uri = "cdn.example/content"`` under ``[api.rpm-content]``.
        3. Run ``rhc configure features enable content``.
    :expectedresults:
        1. The system is not registered.
        2. rhc.conf contains the URI with no scheme.
        3. The command exits 70, rhsm.conf is unchanged, and the system
           is still not registered.
    """
    _disconnect(rhc)
    before = RHSM_CONF.read_bytes()
    RHC_CONF.parent.mkdir(parents=True, exist_ok=True)
    RHC_CONF.write_text(read_config_fixture("invalid-rpm-content.rhc.conf"))

    res = rhc.run("configure", "features", "enable", "content", check=False)

    combined = res.stdout + res.stderr
    assert res.returncode == EXIT_CODE_SOFTWARE, combined
    assert "api.rpm-content.uri" in combined
    assert RHSM_CONF.read_bytes() == before
    assert not rhc.is_registered
