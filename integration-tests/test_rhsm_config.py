"""
:casecomponent: rhc
:requirement: RHSS-291300
:subsystemteam: rhel-sst-csi-client-tools
:caseautomation: Automated
:upstream: Yes

Integration tests for syncing explicit rhc.conf keys into rhsm.conf.
``rhc connect`` writes them before registration; ``rhc configure features
enable`` records feature preferences only and never syncs rhc.conf keys.
(The exception is content management: on a registered host, enabling or
disabling content still sets ``rhsm.manage_repos`` in rhsm.conf through
subscription-manager.)
"""

import configparser
import contextlib
import json
from pathlib import Path

import pytest

from utils import allow_proxy_port_for_selinux, prepare_args_for_connect
from utils.config_fixtures import read_config_fixture
from utils.config_files import preserve_files
from utils.logs import new_log_content
from utils.constants import (
    CONNECT_FEATURES_PREFS_PATH,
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
    SATELLITE_CA_DIR,
    SATELLITE_CA_PATH,
    SATELLITE_HOSTNAME,
    SATELLITE_RPM_CONTENT_URI,
    SATELLITE_SUBSCRIPTIONS_URI,
    TEST_PROXY_NO_PROXY,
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
        ``rhc configure features enable`` on an unregistered system records
        feature preferences only and never writes rhsm.conf. A fully
        commented rhc.conf therefore makes no Config.Set calls.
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
def test_features_enable_does_not_write_registration_target(rhc, restored_rhc_configuration):
    """
    :id: 4e8b2c71-1d5a-4a9e-8f66-0c3b7a9d2e18
    :title: features enable does not write the Satellite registration target
    :description:
        ``rhc configure features enable`` records feature preferences
        only. An explicit ``[api.subscriptions]`` uri and ca-path in
        rhc.conf are written to rhsm.conf by ``rhc connect``, never by
        features enable, which leaves rhsm.conf byte-for-byte unchanged.
    :tags: Tier 1
    :steps:
        1. Disconnect and record rhsm.conf.
        2. Write a Satellite ``[api.subscriptions]`` block to rhc.conf.
        3. Run ``rhc configure features enable content``.
    :expectedresults:
        1. The system is not registered.
        2. rhc.conf contains only the Satellite uri and ca-path.
        3. The command succeeds, rhsm.conf is byte-for-byte unchanged, and
           the system is still not registered.
    """
    _disconnect(rhc)
    RHC_CONF.parent.mkdir(parents=True, exist_ok=True)
    RHC_CONF.write_text(
        read_config_fixture(
            "satellite.rhc.conf",
            SATELLITE_SUBSCRIPTIONS_URI=SATELLITE_SUBSCRIPTIONS_URI,
            SATELLITE_CA_PATH=SATELLITE_CA_PATH,
        )
    )
    before = RHSM_CONF.read_bytes()

    res = rhc.run("configure", "features", "enable", "content", check=False)

    assert res.returncode == 0, (res.stdout, res.stderr)
    assert RHSM_CONF.read_bytes() == before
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
def test_features_enable_content_preserves_connect_time_target_and_proxy(
    external_candlepin, rhc, test_config, restored_rhc_configuration
):
    """
    :id: 6f8c0d92-4b1e-4f2a-9c3d-8e5f1a2b3c4d
    :title: enable content on a registered host preserves the connect-time target and proxy
    :description:
        ``rhc connect`` is the only command that syncs rhc.conf into
        rhsm.conf. On a registered host, enabling content manages only
        ``rhsm.manage_repos``; edits made to rhc.conf after connect must
        not reach rhsm.conf, and a repeated enable must converge without
        changing anything either.
    :tags: Tier 1
    :steps:
        1. Disconnect and disable the content feature (preference cache).
        2. Write the external Candlepin subscriptions URI and a no-proxy
           list to rhc.conf and connect with an activation key.
        3. Change the target and the no-proxy list in rhc.conf.
        4. Run ``rhc configure features enable content`` twice.
    :expectedresults:
        1. The system is not registered.
        2. Connect registers with content off; rhsm.conf holds the
           Candlepin server.hostname/port/prefix, server.no_proxy from
           rhc.conf, and rhsm.manage_repos = 0.
        3. rhc.conf points at the Satellite target with a different
           no-proxy list.
        4. Both runs exit 0, the second reporting content already
           enabled. rhsm.conf keeps the connect-time target and no_proxy
           throughout, and rhsm.manage_repos is 1.
    """
    _disconnect(rhc)

    d = rhc.run("configure", "features", "disable", "content", check=False)
    assert d.returncode == 0, (d.stdout, d.stderr)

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
                "[http.proxy]",
                f'no-proxy = "{TEST_PROXY_NO_PROXY}"',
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
        assert _rhsm_value("rhsm", "manage_repos") == "0"
        assert _rhsm_value("server", "hostname") == host
        assert _rhsm_value("server", "port") == str(port)
        assert _rhsm_value("server", "prefix") == prefix
        assert _rhsm_value("server", "no_proxy") == TEST_PROXY_NO_PROXY

        # Point rhc.conf at a different target and no-proxy list. Only
        # ``rhc connect`` syncs these; features enable must not.
        RHC_CONF.write_text(
            "\n".join(
                [
                    "[api.subscriptions]",
                    f'uri = "{SATELLITE_SUBSCRIPTIONS_URI}"',
                    f'ca-path = "{SATELLITE_CA_PATH}"',
                    "",
                    "[http.proxy]",
                    'no-proxy = "localhost,.changed.example.com"',
                    "",
                ]
            )
        )

        first = rhc.run("configure", "features", "enable", "content", check=False)
        assert first.returncode == 0, (first.stdout, first.stderr)
        assert _rhsm_value("rhsm", "manage_repos") == "1"
        assert _rhsm_value("server", "hostname") == host
        assert _rhsm_value("server", "port") == str(port)
        assert _rhsm_value("server", "prefix") == prefix
        assert _rhsm_value("server", "no_proxy") == TEST_PROXY_NO_PROXY

        second = rhc.run("configure", "features", "enable", "content", check=False)
        assert second.returncode == 0, (second.stdout, second.stderr)
        assert "already enabled" in second.stdout
        assert _rhsm_value("rhsm", "manage_repos") == "1"
        assert _rhsm_value("server", "hostname") == host
        assert _rhsm_value("server", "port") == str(port)
        assert _rhsm_value("server", "prefix") == prefix
        assert _rhsm_value("server", "no_proxy") == TEST_PROXY_NO_PROXY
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
def test_features_enable_preserves_inherited_proxy_until_connect_replaces_it(
    rhc, subman, restored_rhc_configuration,
):
    """
    :id: 5d8a2c71-3f46-4b9e-a105-6c7d2f8e4930
    :title: features enable leaves inherited proxy settings in place until connect replaces them
    :description:
        An explicit empty ``http.proxy.uri`` is a proxy opt-out and the
        Satellite block carries the registration target. Both reach
        rhsm.conf only through ``rhc connect``. ``rhc configure features
        enable`` records preferences only and must leave rhsm.conf, with
        its legacy proxy settings, byte-for-byte unchanged. A connect that
        cannot register (unused activation key, unreachable Satellite host)
        still syncs rhc.conf before Register: the inherited proxy fields
        are cleared, the target, TLS, CA, and RPM content settings are
        written, and the system stays unregistered.
    :tags: Tier 1
    :steps:
        1. Disconnect and seed rhsm.conf with distinctive legacy proxy
           values.
        2. Write the Satellite target (uri, tls-verify, ca-path), the
           RPM content uri, and an explicit empty ``http.proxy.uri`` to
           rhc.conf; ensure the CA file exists (rhc validates it).
        3. Run ``rhc configure features enable content``.
        4. Run ``rhc connect`` with an unused activation key.
    :expectedresults:
        1. rhsm.conf contains the legacy proxy values.
        2. rhc.conf explicitly opts out of proxy use and points at the
           Satellite target.
        3. The command succeeds, rhsm.conf still contains the legacy proxy
           values, and the system remains unregistered.
        4. Connect fails against the unreachable Satellite host and the
           system is not registered. rhsm.conf holds the Satellite
           server.hostname, port, and prefix, server.insecure = 1,
           rhsm.repo_ca_cert and rhsm.ca_cert_dir from rhc.conf,
           rhsm.baseurl from the RPM content uri, and the inherited proxy
           scheme, endpoint, credentials, and no-proxy list are cleared.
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
    before = RHSM_CONF.read_bytes()
    RHC_CONF.parent.mkdir(parents=True, exist_ok=True)
    RHC_CONF.write_text(
        read_config_fixture(
            "satellite-proxy-optout.rhc.conf",
            SATELLITE_SUBSCRIPTIONS_URI=SATELLITE_SUBSCRIPTIONS_URI,
            SATELLITE_CA_PATH=SATELLITE_CA_PATH,
            SATELLITE_RPM_CONTENT_URI=SATELLITE_RPM_CONTENT_URI,
        )
    )
    # rhc validates that an explicit ca-path exists before writing it, so the
    # CA file has to be present for the translation to succeed.
    ca_existed = SATELLITE_CA_PATH.exists()
    if not ca_existed:
        SATELLITE_CA_PATH.parent.mkdir(parents=True, exist_ok=True)
        SATELLITE_CA_PATH.write_bytes(b"test CA")

    try:
        result = rhc.run("configure", "features", "enable", "content", check=False)

        assert result.returncode == 0, (result.stdout, result.stderr)
        assert RHSM_CONF.read_bytes() == before
        assert not rhc.is_registered

        # The Satellite host is unreachable and the activation key is a
        # unused, so Register fails. The rhc.conf sync will happen first.
        connect = rhc.run(
            "connect",
            "--organization",
            "unused",
            "--activation-key",
            "unused",
            check=False,
        )
        assert connect.returncode != 0, (connect.stdout, connect.stderr)
        assert not rhc.is_registered

        assert _rhsm_value("server", "hostname") == SATELLITE_HOSTNAME
        assert _rhsm_value("server", "port") == "443"
        assert _rhsm_value("server", "prefix") == "/subscription"
        assert _rhsm_value("server", "insecure") == "1"
        assert _rhsm_value("rhsm", "repo_ca_cert") == str(SATELLITE_CA_PATH)
        assert _rhsm_value("rhsm", "ca_cert_dir") == SATELLITE_CA_DIR
        assert _rhsm_value("rhsm", "baseurl") == SATELLITE_RPM_CONTENT_URI
        assert _rhsm_value("server", "proxy_scheme") == "http"
        for key in (
            "proxy_hostname",
            "proxy_port",
            "proxy_user",
            "proxy_password",
            "no_proxy",
        ):
            assert _rhsm_value("server", key) in (None, "")
    finally:
        if not ca_existed:
            SATELLITE_CA_PATH.unlink(missing_ok=True)
        _disconnect(rhc)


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
def test_features_enable_ignores_invalid_subscriptions_uri(rhc, restored_rhc_configuration):
    """
    :id: b2e7c814-5f0a-4d93-9e21-7c4a1b6d8e05
    :title: features enable accepts an unusable subscriptions URI
    :description:
        ``rhc configure features enable`` does not translate rhc.conf into
        rhsm.conf, so an explicit http subscriptions URI is neither
        validated nor rejected. The command succeeds and leaves rhsm.conf
        unchanged; ``rhc connect`` still rejects the same file.
    :tags: Tier 1
    :steps:
        1. Disconnect.
        2. Write ``uri = "http://satellite.example.com/subscription"``.
        3. Run ``rhc configure features enable content``.
    :expectedresults:
        1. The system is not registered.
        2. rhc.conf contains the http URI.
        3. The command succeeds, rhsm.conf is unchanged, and the system is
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

    res = rhc.run("configure", "features", "enable", "content", check=False)

    assert res.returncode == 0, (res.stdout, res.stderr)
    assert RHSM_CONF.read_bytes() == before
    assert not rhc.is_registered


@pytest.mark.tier1
def test_features_enable_does_not_write_rpm_content_baseurl(rhc, restored_rhc_configuration):
    """
    :id: 3f6a1c90-8d24-4e17-b5a2-9c0e7d4f18ab
    :title: features enable does not write an RPM content URI to rhsm.baseurl
    :description:
        An explicit ``[api.rpm-content]`` uri is written to rhsm.baseurl by
        ``rhc connect`` only. ``rhc configure features enable`` records
        feature preferences only and leaves rhsm.conf byte-for-byte
        unchanged.
    :tags: Tier 1
    :steps:
        1. Disconnect and record rhsm.conf.
        2. Write an ``[api.rpm-content]`` block with a uri, tls-verify, and
           ca-path.
        3. Run ``rhc configure features enable content``.
    :expectedresults:
        1. The system is not registered.
        2. rhc.conf contains only the RPM content block.
        3. The command succeeds, rhsm.conf is byte-for-byte unchanged, and
           the system is still not registered.
    """
    _disconnect(rhc)
    RHC_CONF.parent.mkdir(parents=True, exist_ok=True)
    RHC_CONF.write_text(
        read_config_fixture(
            "rpm-content.rhc.conf",
            SATELLITE_RPM_CONTENT_URI=SATELLITE_RPM_CONTENT_URI,
            SATELLITE_CA_PATH=SATELLITE_CA_PATH,
        )
    )
    before = RHSM_CONF.read_bytes()

    res = rhc.run("configure", "features", "enable", "content", check=False)

    assert res.returncode == 0, (res.stdout, res.stderr)
    assert RHSM_CONF.read_bytes() == before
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
        Values available only from rhsm.conf or compiled defaults are
        fallback inputs. Only ``rhc connect`` writes explicit rhc.conf
        values back; neither it nor ``rhc configure features enable`` may
        write fallback values.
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


@pytest.mark.tier1
def test_features_enable_ignores_invalid_rpm_content_uri(rhc, restored_rhc_configuration):
    """
    :id: 6d1b8e45-2a73-4c09-8f16-5e9a0b3c7d22
    :title: features enable accepts an unusable RPM content URI
    :description:
        ``rhc configure features enable`` does not translate rhc.conf into
        rhsm.conf, so an explicit RPM content URI with no scheme is neither
        validated nor rejected. The command succeeds and leaves rhsm.conf
        unchanged; ``rhc connect`` still rejects the same file.
    :tags: Tier 1
    :steps:
        1. Disconnect.
        2. Write ``uri = "cdn.example/content"`` under ``[api.rpm-content]``.
        3. Run ``rhc configure features enable content``.
    :expectedresults:
        1. The system is not registered.
        2. rhc.conf contains the URI with no scheme.
        3. The command succeeds, rhsm.conf is unchanged, and the system is
           still not registered.
    """
    _disconnect(rhc)
    before = RHSM_CONF.read_bytes()
    RHC_CONF.parent.mkdir(parents=True, exist_ok=True)
    RHC_CONF.write_text(read_config_fixture("invalid-rpm-content.rhc.conf"))

    res = rhc.run("configure", "features", "enable", "content", check=False)

    combined = res.stdout + res.stderr
    assert res.returncode == 0, combined
    assert RHSM_CONF.read_bytes() == before
    assert not rhc.is_registered
