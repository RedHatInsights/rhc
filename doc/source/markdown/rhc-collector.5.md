% rhc-collector 5

# NAME

rhc-collector - execute a data collector and upload its archive

# SYNOPSIS

```
/usr/libexec/rhc/rhc-collector run COLLECTOR
```

# DESCRIPTION

**rhc-collector** is the binary responsible for executing a data collector, compressing the collected data into an archive, and uploading it to Red Hat's Ingress service. It is normally invoked by systemd service units and not run directly by users.

The binary performs the following steps for a given collector:

1. Loads the collector configuration from **/usr/lib/rhc/collectors/**_COLLECTOR_**.toml**.
2. Creates a private temporary workspace at `/var/tmp/rhc-*/`.
3. Executes the collector binary at **/usr/libexec/rhc/collectors/**_COLLECTOR_ with the **collect** subcommand, using the workspace's **workdir** directory as the working directory.
4. If the collector exits with a non-zero status, the workspace is removed and **rhc-collector** exits with an error.
5. Compresses the working directory into a **.tar.xz** archive in the workspace.
6. Uploads the archive to the Ingress service.
7. Removes the workspace and its contents.

# COMMANDS

**run** *COLLECTOR*
: Execute the full collection workflow for the specified collector (load configuration, create temporary directory, run the collector, compress, upload, clean up).

# COLLECTOR API

Each data collector is an executable shipped as part of an RPM package. Collectors must conform to the following API contract.

## Identification

Each collector has a unique ID in reverse-domain notation (e.g., **com.redhat.minimal**, **org.foreman**). The ID must match the regular expression **^[a-z0-9]+\.[a-z0-9]+(\.[a-z0-9]+)*$**.

## Executable

The collector executable must be installed at **/usr/libexec/rhc/collectors/**_COLLECTOR_. It must implement a **collect** subcommand that writes collected data into the current working directory.

The collector must not perform any network communication or upload. It only collects data into the working directory; **rhc-collector** handles compression and upload.

When invoked directly (`/path/to/COLLECTOR collect`), the binary saves its data to the current working directory. It is usually picked up by `rhc-collector` to be compressed and uploaded, but when run manually, it allows for manual inspection of the payload without uploading it anywhere.

### SELinux confinement

Third-party collectors that do not ship their own SELinux policy run under the **rhc_collector_plugin_t** domain. This domain enforces the no-network contract above and additionally denies execution of system binaries and interpreters (**corecmd_exec_bin**, **corecmd_exec_shell** are not granted). As a result, interpreted collectors using a shebang (e.g. **#!/usr/bin/python**, **#!/bin/bash**) will be denied execution of the interpreter binary.

Compiled, statically-linked collectors work under this fallback domain without additional policy. Interpreted collectors, or any collector requiring network, credentials, or additional privileges, must ship their own SELinux exec type and domain. See **selinux/rhc.te** and **selinux/rhc.if** for the pattern used by **com.redhat.minimal**.

## Configuration file

Each collector must ship a TOML configuration file at **/usr/lib/rhc/collectors/**_COLLECTOR_**.toml** with the following structure:

```
[meta]
name = "Minimal Host Inventory Collector"
feature = "analytics"
type = "ingress"

[systemd]
service = "rhc-collector-com.redhat.minimal.service"
timer = "rhc-collector-com.redhat.minimal.timer"

[ingress]
user = "root"
group = "root"
content_type = "application/vnd.redhat.advisor.minimal"
```

### meta section

**meta.name** (required)
: Human-readable name of the collector.

**meta.feature** (optional)
: Reserved for future use. Only **"analytics"** value is supported.

**meta.type** (required)
: Must be set to **"ingress"** for data collectors that use the standard upload workflow.

### systemd section

**systemd.service** (required)
: Name of the systemd service unit that runs this collector (e.g., **"rhc-collector-com.redhat.minimal.service"** or **"insights-core.service"**). Must be a valid systemd unit name ending in **.service**.

**systemd.timer** (required)
: Name of the systemd timer unit that schedules this collector (e.g., **"rhc-collector-com.redhat.minimal.timer"** or **"insights-core.timer"**). Must be a valid systemd unit name ending in **.timer**.

### ingress section

**ingress.user** (optional)
: System user under which the collector runs. Defaults to **"root"**.

**ingress.group** (optional)
: System group under which the collector runs. Defaults to **"root"**.

**ingress.content_type** (required)
: MIME content type used when uploading the archive to the Ingress service (e.g., **"application/vnd.redhat.advisor.minimal"**).

## systemd units

Each collector must ship a systemd service and timer unit. Unit names are declared in the collector TOML **[systemd]** section and may use any valid systemd unit name (see **systemd.unit(5)**). A common convention is **rhc-collector-**_COLLECTOR_**.service** / **.timer**, but other names are allowed when a collector shares units across products or RHEL major versions.

The service unit invokes **/usr/libexec/rhc/rhc-collector run** _COLLECTOR_.

# FILES

**/usr/libexec/rhc/rhc-collector**
: The rhc-collector binary.

**/usr/libexec/rhc/collectors/**
: Directory containing collector executables. Each file name matches the collector ID.

**/usr/lib/rhc/collectors/**
: Directory containing collector TOML configuration files.

**/var/tmp/rhc-*/**
: Temporary workspace created for each collection and removed afterward.

**/var/cache/rhc/collectors/**
: Directory containing cached execution data (start time, finish time, exit code) in JSON format.

# EXIT STATUS

**0**: Collection and upload completed successfully.

**Non-zero**: An error occurred.

# SEE ALSO

**rhc(1)**, **rhc-collector(8)**, **rhc-connect(8)**
