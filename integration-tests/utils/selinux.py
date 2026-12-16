import subprocess
from contextlib import contextmanager


def _run_semanage(command):
    """Run semanage and include its diagnostic output in failures."""
    try:
        return subprocess.run(
            command,
            check=True,
            capture_output=True,
            text=True,
        )
    except subprocess.CalledProcessError as exc:
        details = []
        if exc.stderr and exc.stderr.strip():
            details.append(f"stderr:\n{exc.stderr.strip()}")
        if exc.stdout and exc.stdout.strip():
            details.append(f"stdout:\n{exc.stdout.strip()}")
        message = str(exc)
        if details:
            message += "\n" + "\n".join(details)
        raise RuntimeError(message) from exc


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


def _parse_port_range(port_range):
    lower, separator, upper = port_range.partition("-")
    try:
        start = int(lower)
        end = int(upper) if separator else start
    except ValueError:
        return None
    if not 1 <= start <= end <= 65535:
        return None
    return start, end


def _selinux_tcp_port_mappings(port, *, custom_only=False):
    command = ["semanage", "port", "-l"]
    if custom_only:
        command.append("-C")
    result = _run_semanage(command)
    mappings = set()
    for line in result.stdout.splitlines():
        fields = line.split(None, 2)
        if len(fields) != 3:
            continue
        port_type, protocols, ranges = fields
        if "tcp" not in protocols.split(","):
            continue
        for item in ranges.split(","):
            bounds = _parse_port_range(item.strip())
            if bounds is None:
                continue
            start, end = bounds
            if start <= port <= end:
                mappings.add((port_type, start, end))
    return sorted(mappings)


def _is_exact_port_mapping(mapping, port):
    return mapping[1] == port and mapping[2] == port


def _format_port_mappings(mappings):
    if not mappings:
        return "none"
    formatted = []
    for port_type, start, end in mappings:
        port_range = str(start) if start == end else f"{start}-{end}"
        formatted.append(f"{port_type} tcp {port_range}")
    return ", ".join(formatted)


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
        current_mappings = _selinux_tcp_port_mappings(port)
        local_mappings = _selinux_tcp_port_mappings(port, custom_only=True)
    except FileNotFoundError:
        yield
        return

    exact_mappings = [
        mapping for mapping in current_mappings if _is_exact_port_mapping(mapping, port)
    ]
    local_exact_mappings = [
        mapping for mapping in local_mappings if _is_exact_port_mapping(mapping, port)
    ]
    local_ranges = [
        mapping for mapping in local_mappings if not _is_exact_port_mapping(mapping, port)
    ]
    exact_types = {mapping[0] for mapping in exact_mappings}
    local_exact_types = {mapping[0] for mapping in local_exact_mappings}

    if len(local_exact_types) > 1:
        raise RuntimeError(
            f"Multiple local SELinux types are configured for TCP port {port}: "
            f"{_format_port_mappings(local_exact_mappings)}"
        )

    local_type = next(iter(local_exact_types), None)
    if local_type == "squid_port_t":
        yield
        return

    if local_type is not None:
        # A local exact mapping exists, so modify it and restore its type below.
        action = "-m"
    elif local_ranges:
        local_range_types = {mapping[0] for mapping in local_ranges}
        if local_range_types == {"squid_port_t"}:
            if exact_types - {"squid_port_t"}:
                raise RuntimeError(
                    f"TCP port {port} has conflicting exact and local range mappings: "
                    f"exact: {_format_port_mappings(exact_mappings)}; "
                    f"local: {_format_port_mappings(local_ranges)}"
                )
            yield
            return
        raise RuntimeError(
            f"TCP port {port} is covered by a local SELinux range; "
            f"refusing to change it: {_format_port_mappings(local_ranges)}"
        )
    else:
        if len(exact_types) > 1:
            raise RuntimeError(
                f"Multiple exact SELinux types are configured for TCP port {port}: "
                f"{_format_port_mappings(exact_mappings)}"
            )
        if "squid_port_t" in exact_types:
            yield
            return

        if exact_mappings:
            action = "-m"
        else:
            range_mappings = [
                mapping
                for mapping in current_mappings
                if not _is_exact_port_mapping(mapping, port)
            ]
            range_types = {mapping[0] for mapping in range_mappings}
            if "squid_port_t" in range_types and range_types <= {
                "squid_port_t",
                "unreserved_port_t",
            }:
                yield
                return
            if range_types - {"unreserved_port_t"}:
                raise RuntimeError(
                    f"TCP port {port} has no exact SELinux mapping and overlaps "
                    f"non-generic ranges: {_format_port_mappings(range_mappings)}"
                )
            # -m needs an exact record. A port covered only by the generic
            # unreserved range needs a new exact local record, added with -a.
            action = "-a"

    _run_semanage(
        [
            "semanage",
            "port",
            action,
            "-t",
            "squid_port_t",
            "-p",
            "tcp",
            str(port),
        ]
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
        _run_semanage(restore_command)
