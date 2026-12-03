import subprocess
import sh
import json
import time
import urllib.error
import urllib.parse
import urllib.request
import hashlib
import logging
from contextlib import suppress

from utils.constants import OAUTH_DEFAULT_SCOPE, YGGDRASIL_SERVICE_NAME

logger = logging.getLogger(__name__)


def yggdrasil_service_is_active():
    """Method to verify if yggdrasil is in active/inactive state
    :return: True if yggdrasil in active state else False
    """
    try:
        stdout = sh.systemctl("is-active", YGGDRASIL_SERVICE_NAME).strip()
        return stdout == "active"
    except sh.ErrorReturnCode_3:
        return False


def poll_until(predicate, timeout_s=120, interval_s=0.5):
    """Return True if ``predicate()`` becomes true before ``timeout_s`` seconds."""
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval_s)
    return False


def prepare_args_for_connect(
    test_config,
    auth: str = "activation-key",
    credentials: dict = None,
    output_format: str = None,
    content_template: str = None,
):
    """Method to create arguments to be passed in 'rhc connect' command.

    This method expects either auth type or custom credentials.

    Args:
        test_config: Test configuration object
        auth: Authentication method. Default is "activation-key" (preferred).
              Use "basic" only when specifically testing username/password auth.
        credentials: Custom credentials dict (overrides auth parameter)
        output_format: Output format (e.g., "json")
        content_template: Content template name
    """
    args = []
    if credentials:
        for k, v in credentials.items():
            try:
                value = test_config.get(v)
                value = value[0] if isinstance(value, list) else value
            except KeyError:
                value = v
            if value:
                args.extend([f"--{k}", value])

    elif auth:
        if auth == "basic":
            args.extend(
                [
                    "--username",
                    test_config.get("candlepin.username"),
                    "--password",
                    test_config.get("candlepin.password"),
                ]
            )

        elif auth == "activation-key":
            args.extend(
                [
                    "--activation-key",
                    test_config.get("candlepin.activation_keys")[0],
                    "--organization",
                    test_config.get("candlepin.org"),
                ]
            )

    if output_format:
        args.extend(["--format", output_format])

    if content_template:
        args.extend(["--content-template", content_template])

    logger.warning(
        "DEBUG connect args: auth=%r org=%r key_fp=%s content_template=%r username=%r",
        auth,
        test_config.get("candlepin.org"),
        [hashlib.sha256(k.encode()).hexdigest()[:12]
         for k in (test_config.get("candlepin.activation_keys") or [])],
        content_template,
        test_config.get("candlepin.username"),
    )

    return args


def configure_proxy_rhsm(subman, test_config, auth_proxy=False):
    """
    Configures the system to use proxy settings and stage server.

    Steps:
    1. Configure subscription-manager to use proxy
    2. Configure insights-client to use proxy
    3. Configure yggdrasil config.toml to use intended server(e.g. stage server)
    4. Set up systemd service environment for proxy
    5. Reload systemd daemon
    """
    try:
        service_name = YGGDRASIL_SERVICE_NAME

        # Get proxy configuration from settings.toml
        if auth_proxy:
            proxy_host = test_config.get("auth_proxy.host")
            proxy_user = test_config.get("auth_proxy.username")
            proxy_pass = test_config.get("auth_proxy.password")
            proxy_port = str(test_config.get("auth_proxy.port"))
            proxy_user_enc = urllib.parse.quote(str(proxy_user), safe="")
            proxy_pass_enc = urllib.parse.quote(str(proxy_pass), safe="")
            proxy_url = f"http://{proxy_user_enc}:{proxy_pass_enc}@{proxy_host}:{proxy_port}"
        else:
            proxy_host = test_config.get("noauth_proxy.host")
            proxy_port = str(test_config.get("noauth_proxy.port"))
            proxy_url = f"http://{proxy_host}:{proxy_port}"

        # Configure subscription-manager rhsm.conf
        hostname = test_config.get("candlepin.host")
        baseurl = test_config.get("candlepin.baseurl")

        subman.config(server_hostname=hostname)
        subman.config(rhsm_baseurl=baseurl)
        subman.config(server_proxy_hostname=proxy_host)
        subman.config(server_proxy_port=proxy_port)

        if auth_proxy:
            subman.config(server_proxy_user=proxy_user)
            subman.config(server_proxy_password=proxy_pass)

        # Label the proxy port as squid_port_t so SELinux allows rhc and
        # insights-core processes to connect to it. The insights-core policy
        # no longer permits connections to http_cache_port_t.
        with suppress(FileNotFoundError, subprocess.CalledProcessError):
            subprocess.run(
                [
                    "semanage",
                    "port",
                    "-a",
                    "-t",
                    "squid_port_t",
                    "-p",
                    "tcp",
                    proxy_port,
                ],
                check=True,
                capture_output=True,
                text=True,
            )

        print(f"Proxy configuration completed for {service_name}")
        return proxy_url

    except Exception as e:
        print(f"Error during stage configuration: {e}")
        return False


def get_access_token_client_credentials(
    token_url,
    client_id,
    client_secret,
    *,
    scope=OAUTH_DEFAULT_SCOPE,
    proxies=None,
):
    """
    Obtain an access token using OAuth2 client_credentials (service account style).

    ``token_url`` is typically ``sso_token_url`` in settings (realm …/protocol/openid-connect/token).
    """
    body = urllib.parse.urlencode(
        {
            "grant_type": "client_credentials",
            "client_id": client_id,
            "client_secret": client_secret,
            "scope": scope,
        }
    ).encode()

    request = urllib.request.Request(
        token_url,
        data=body,
        method="POST",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    opener = urllib.request.build_opener()
    if proxies:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler(proxies))
    try:
        with opener.open(request, timeout=120) as resp:
            payload = json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        detail = e.read().decode(errors="replace")[:800]
        raise RuntimeError(
            f"SSO token exchange failed (HTTP {e.code}): {detail}"
        ) from e

    access = payload.get("access_token")
    if not access:
        raise ValueError(
            "token response contained no access_token; "
            f"keys={list(payload.keys())}"
        )
    return access
