import subprocess
from contextlib import contextmanager


def _get_selinux_mode():
    """Get current SELinux mode (Enforcing, Permissive, or Disabled)."""
    try:
        result = subprocess.run(["getenforce"], capture_output=True, text=True, check=True)
        return result.stdout.strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        return "Disabled"


def is_selinux_disabled():
    """Check if SELinux is disabled."""
    return _get_selinux_mode() == "Disabled"


def label_type(path):
    """Get the type of a SELinux label for a given path."""
    context = subprocess.check_output(["stat", "-c", "%C", path], text=True).strip()
    context_parts = context.split(":")
    if len(context_parts) < 4:
        raise AssertionError(f"{path} has no SELinux type in context '{context}'")
    return context_parts[2]


def _port_range_contains(port, port_range):
    lower, separator, upper = port_range.partition("-")
    try:
        start = int(lower)
        end = int(upper) if separator else start
    except ValueError:
        return False
    return start <= port <= end


def _selinux_tcp_port_type(port, *, custom_only=False):
    command = ["semanage", "port", "-l"]
    if custom_only:
        command.append("-C")
    result = subprocess.run(
        command,
        check=True,
        capture_output=True,
        text=True,
    )
    port_types = set()
    for line in result.stdout.splitlines():
        fields = line.split(None, 2)
        if len(fields) != 3:
            continue
        port_type, protocols, ranges = fields
        if "tcp" not in protocols.split(","):
            continue
        if any(
            _port_range_contains(port, item.strip())
            for item in ranges.split(",")
        ):
            port_types.add(port_type)

    if len(port_types) > 1:
        raise RuntimeError(f"Multiple SELinux types are configured for TCP port {port}")
    return next(iter(port_types), None)


@contextmanager
def allow_proxy_port_for_selinux(proxy_port):
    """Temporarily label a test proxy port ``squid_port_t`` under SELinux."""
    if is_selinux_disabled():
        yield
        return

    port = int(proxy_port)
    if not 1 <= port <= 65535:
        raise ValueError(f"Invalid TCP proxy port: {proxy_port}")

    try:
        current_type = _selinux_tcp_port_type(port)
    except FileNotFoundError:
        yield
        return

    if current_type == "squid_port_t":
        yield
        return

    try:
        local_type = _selinux_tcp_port_type(port, custom_only=True)
    except FileNotFoundError:
        local_type = None

    action = "-m" if current_type is not None else "-a"
    subprocess.run(
        [
            "semanage",
            "port",
            action,
            "-t",
            "squid_port_t",
            "-p",
            "tcp",
            str(port),
        ],
        check=True,
        capture_output=True,
        text=True,
    )

    try:
        yield
    finally:
        if local_type is not None:
            restore_action = "-m"
            restore_type = local_type
        else:
            # Removing our local override reveals the original policy mapping,
            # if one existed, and removes the port if it was previously absent.
            restore_action = "-d"
            restore_type = None

        restore_command = ["semanage", "port", restore_action]
        if restore_type is not None:
            restore_command.extend(["-t", restore_type])
        restore_command.extend(["-p", "tcp", str(port)])
        subprocess.run(
            restore_command,
            check=True,
            capture_output=True,
            text=True,
        )
