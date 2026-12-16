"""
Centralized constants for rhc integration tests.

All shared paths, service names, feature definitions, and other constants
used across test modules live here.

To add a new feature:
1. Add mapping entry in FEATURE_MAPPING (CLI name -> JSON name).
   The order must be the same as in the --help message.
2. If the feature has dependencies, add them to FEATURE_DEPENDENCIES.
3. Tests will automatically include the new feature in parameterized tests.
"""

from pathlib import Path

# ---------------------------------------------------------------------------
# Filesystem paths
# ---------------------------------------------------------------------------
RHC_COLLECTOR = "/usr/libexec/rhc/rhc-collector"
TIMER_CACHE_DIR = "/var/cache/rhc/collectors"
COLLECTOR_CONFIG_DIR = "/usr/lib/rhc/collectors"
COLLECTOR_BIN_DIR = "/usr/libexec/rhc/collectors"
LOG_FILE_PATH = "/var/log/rhc/rhc.log"
LOGROTATE_CONFIG_PATH = "/etc/logrotate.d/rhc"
CONNECT_FEATURES_PREFS_PATH = "/var/lib/rhc/rhc-connect-features-prefs.json"
REDHAT_REPO_FILE = "/etc/yum.repos.d/redhat.repo"
COMPLETION_SCRIPT = "/usr/share/bash-completion/completions/rhc"
RHC_CONF_PATH = "/etc/rhc/rhc.conf"
RHSM_CONF_PATH = "/etc/rhsm/rhsm.conf"
INSIGHTS_CLIENT_CONF_PATH = "/etc/insights-client/insights-client.conf"
PACKAGED_RHC_CONF_PATH = Path(__file__).resolve().parents[2] / "data" / "config" / "rhc.conf"
RHC_CONF_EXPECTED_MODE = 0o640
RHC_CONF_SELINUX_TYPE = "etc_t"

# ---------------------------------------------------------------------------
# Varlink
# ---------------------------------------------------------------------------
VARLINK_SOCKET_ADDRESS = "unix:/run/rhc/com.redhat.rhc"
VARLINK_METHOD_COLLECTOR_INFO = "com.redhat.rhc.collector.Info"
VARLINK_METHOD_COLLECTOR_LIST = "com.redhat.rhc.collector.List"

# ---------------------------------------------------------------------------
# Systemd unit names
# ---------------------------------------------------------------------------
RHC_SERVER_SOCKET = "rhc-server.socket"
RHC_SERVER_SERVICE = "rhc-server.service"
YGGDRASIL_SERVICE_NAME = "yggdrasil"
YGGDRASIL_SERVICE_UNIT = "yggdrasil.service"
RHSM_SERVICE_UNIT = "rhsm.service"

# ---------------------------------------------------------------------------
# Shipped minimal collector
# ---------------------------------------------------------------------------
MINIMAL_COLLECTOR_ID = "com.redhat.minimal"
MINIMAL_COLLECTOR_NAME = "Minimal Host Inventory Collector"
MINIMAL_COLLECTOR_CONFIG_PATH = f"{COLLECTOR_CONFIG_DIR}/{MINIMAL_COLLECTOR_ID}.toml"
MINIMAL_TIMER_UNIT = f"rhc-collector-{MINIMAL_COLLECTOR_ID}.timer"
MINIMAL_SERVICE_UNIT = f"rhc-collector-{MINIMAL_COLLECTOR_ID}.service"

# ---------------------------------------------------------------------------
# Feature definitions
# ---------------------------------------------------------------------------
FEATURE_MAPPING = {
    "content": "content",
    "analytics": "analytics",
    "remote-management": "remote_management",
}
ALL_FEATURES_CLI = list(FEATURE_MAPPING.keys())
ALL_FEATURES_JSON = list(FEATURE_MAPPING.values())
FEATURE_DEPENDENCIES = {
    "remote-management": ["content", "analytics"],
}
CONFIGURE_FEATURES_STATUS_JSON_KEYS = frozenset({"connected", "features"})
CONFIGURE_FEATURES_JSON_FEATURE_KEYS = frozenset(FEATURE_MAPPING.values())

# ---------------------------------------------------------------------------
# OAuth
# ---------------------------------------------------------------------------
OAUTH_DEFAULT_SCOPE = "openid api.iam.service_accounts"

# ---------------------------------------------------------------------------
# CLI exit codes
# ---------------------------------------------------------------------------
EXIT_CODE_USAGE = 64
EXIT_CODE_DATA_FORMAT = 65
EXIT_CODE_UNAVAILABLE = 69
EXIT_CODE_SOFTWARE = 70

# ---------------------------------------------------------------------------
# Configuration integration tests
# ---------------------------------------------------------------------------
DEFAULT_SUBSCRIPTIONS_URI = "https://subscription.rhsm.redhat.com/subscription"
DEFAULT_RPM_CONTENT_URI = "https://cdn.redhat.com"
DEFAULT_INSIGHTS_INGRESS_URI = "https://cert.console.redhat.com/api/ingress/v1/upload"
DEFAULT_INSIGHTS_INVENTORY_URI = "https://cert.console.redhat.com/api/inventory/v1/hosts"
STAGE_INSIGHTS_INGRESS_URI = "https://cert.console.stage.redhat.com/api/ingress/v1/upload"
HOSTED_SUBSCRIPTION_HOSTNAME = "subscription.rhsm.redhat.com"
STAGE_SUBSCRIPTION_HOSTNAME = "subscription.rhsm.stage.redhat.com"
SATELLITE_HOSTNAME = "satellite.example.com"
SATELLITE_SUBSCRIPTIONS_URI = "https://satellite.example.com/subscription"
SATELLITE_RPM_CONTENT_URI = "https://satellite.example.com/pulp/content"
SATELLITE_INSIGHTS_INGRESS_URI = (
    "https://satellite.example.com/redhat_access/r/insights/platform/ingress/v1/upload"
)
SATELLITE_INSIGHTS_INVENTORY_URI = (
    "https://satellite.example.com/redhat_access/r/insights/platform/inventory/v1"
)
CUSTOM_INSIGHTS_INVENTORY_URI = "https://inventory.example.com/api/v1/hosts"
CUSTOM_INSIGHTS_INGRESS_URI = "https://custom.example.com:8443/upload?target=custom"
RHSM_CA_DIR = "/etc/rhsm/ca/"
HOSTED_CA_CERT_NAME = "redhat-uep.pem"
SATELLITE_CA_CERT_NAME = "katello-server-ca.pem"
SATELLITE_CA_PATH = Path(RHSM_CA_DIR) / SATELLITE_CA_CERT_NAME
SATELLITE_CA_DIR = str(SATELLITE_CA_PATH.parent) + "/"
RPM_CONTENT_CA_SENTINEL_PATH = f"{RHSM_CA_DIR}rpm-content-must-not-win.pem"
RHSM_DIRECT_CA_PATH = "/opt/rhsm/ca/direct-ca.pem"
RHSM_BASE_CA_DIR = "/opt/rhsm"
RHSM_INTERPOLATED_CA_DIR = f"{RHSM_BASE_CA_DIR}/ca"
RHSM_INTERPOLATED_CA_PATH = f"{RHSM_INTERPOLATED_CA_DIR}/katello-server-ca.pem"
RHSM_LITERAL_PROXY_USER = "proxy#user"
RHSM_LITERAL_PROXY_PASSWORD = "semi;colon#tail"  # notsecret
RHSM_LITERAL_NO_PROXY = "localhost;example.com"
TEST_PROXY_URI = "https://proxy.example.com:3128"
TEST_PROXY_HOST = "proxy.example.com"
TEST_PROXY_PORT = "3128"
TEST_RHSM_PROXY_URI = "https://proxy.example.com:8443"
TEST_RHSM_PROXY_HOST = "proxy.example.com"
TEST_RHSM_PROXY_PORT = "8443"
LEGACY_RHSM_PROXY_URI = "http://legacy-proxy.example.com:3128"
LEGACY_RHSM_PROXY_HOST = "legacy-proxy.example.com"
LEGACY_RHSM_PROXY_PORT = "3128"
UNRESOLVABLE_LEGACY_PROXY_HOST = "legacy-proxy.example.invalid"
LEGACY_RHSM_PROXY_USERNAME = "legacy-proxy-user"
LEGACY_RHSM_PROXY_PASSWORD = "legacy-proxy-password"  # notsecret
LEGACY_RHSM_NO_PROXY = "localhost,.legacy.example.com"
EXPLICIT_TEST_PROXY_URI = "http://explicit-proxy.example.com:8080"
TEST_PROXY_USERNAME = "proxy#user"
TEST_PROXY_PASSWORD = "semi;colon"  # notsecret
TEST_PROXY_NO_PROXY = "localhost,.example.com"
INVALID_PROXY_URI = "http://proxy.example.invalid:bad port"
INVALID_PROXY_USERNAME = "rhc-proxy-user-must-not-leak"
INVALID_PROXY_PASSWORD = "rhc-proxy-password-must-not-leak"  # notsecret

# ---------------------------------------------------------------------------
# Mock collector exit code
# ---------------------------------------------------------------------------
EXIT_CODE_MOCK_MINIMAL_COLLECTOR_EXECUTABLE = 42

# ---------------------------------------------------------------------------
# Test data
# ---------------------------------------------------------------------------
INVALID_CREDENTIAL = "xpto123"  # notsecret
