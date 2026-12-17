%if 0%{?rhel} || 0%{?centos}
# Enable rhcd->yggdrasil compatibility scriptlets and files by default.
# RHEL/CentOS Stream shipped rhc with yggdrasil as rhcd and need migration logic.
%bcond_without rhcd_compat
%else
%bcond_with rhcd_compat
%endif
%bcond_without check
%if (0%{?rhel} && 0%{?rhel} < 11) || (0%{?fedora} && 0%{?fedora} < 46)
# Require Yggdrasil and its integrations in select versions.
%bcond_without yggdrasil
%else
%bcond_with yggdrasil
%endif

# https://github.com/redhatinsights/rhc
%global goipath         github.com/redhatinsights/rhc
Version:                0.3.19
%global tag             v%{version}


%global selinuxtype targeted
%global selinux_modulename rhc
%global selinux_policy_version 42.1.8

%gometa -L -f

%global golicenses      LICENSE
%global godocs          CONTRIBUTING.md README.md

%global setup_flags     -Dvendor=True
%if %{with rhcd_compat}
%global setup_flags     %{setup_flags} -Drhcd_compatibility=True
%endif

Name:    rhc
Release: %autorelease
Epoch:   1
Summary: rhc connects the system to Red Hat hosted services
License: Apache-2.0 AND BSD-2-Clause AND BSD-3-Clause AND GPL-3.0-only AND MIT
URL:     %{gourl}

Source0: %{gosource}
Source1: %{name}-%{version}-vendor.tar.bz2
%if 0%{?fedora}
Source2: go-vendor-tools.toml
%endif

%if (0%{?rhel} && 0%{?rhel} < 11) || (0%{?centos} && 0%{?centos} == 10)
Recommends:         insights-client
%endif

Requires:           %{name}-server = %{epoch}:%{version}-%{release}
Requires:           subscription-manager
%if %{with yggdrasil}
Requires:           yggdrasil >= 0.4
%endif
%if 0%{?rhel} && 0%{?rhel} < 11
Requires:           yggdrasil-worker-package-manager
%endif

%if %{with rhcd_compat}
# semanage is called in %post/%postun to manage the rhcd_t SELinux type.
Requires(post):     policycoreutils-python-utils
%endif

%if 0%{?fedora}
# Fedora defines its own dependency vendorization policy, different from RHEL.
# These build-time dependencies only exist for Fedora.
BuildRequires:  go-vendor-tools
BuildRequires:  askalono-cli
%endif

BuildRequires:      git-core
BuildRequires:      golang
BuildRequires:      go-rpm-macros
BuildRequires:      systemd-rpm-macros
BuildRequires:      selinux-policy-devel
BuildRequires:      pkgconfig(dbus-1)
BuildRequires:      pkgconfig(systemd)
BuildRequires:      pkgconfig(bash-completion)

# Pull rhc-selinux when the targeted SELinux policy is installed.
Requires: ((%{name}-selinux >= %{version}-%{release}) if selinux-policy-%{selinuxtype})
%if %{with check}
BuildRequires:      /usr/bin/dbus-launch
%endif

%global common_description %{expand:
%{name} is a client tool and daemon that connects the system to Red Hat hosted
services enabling system and subscription management.}

%description
%{common_description}

%package server
Summary:        Varlink service for Red Hat Subscription Management and data collectors
# Before the split, the server binary, units and preset were owned by rhc.
# Refuse to install alongside any older rhc that still ships those files.
Conflicts:      %{name} < %{epoch}:%{version}-%{release}

%description server
Varlink service providing Red Hat Subscription Management and data collector APIs.

%package selinux
Summary:        SELinux policy for rhc-collector
License:        Apache-2.0
BuildArch:      noarch
Requires:           selinux-policy >= %{selinux_policy_version}
Requires:           selinux-policy-%{selinuxtype} >= %{selinux_policy_version}
Requires(post):     selinux-policy-base >= %{selinux_policy_version}
Requires(post):     libselinux-utils
Requires(post):     policycoreutils
Requires(post):     selinux-policy-%{selinuxtype}
Requires(postun):   libselinux-utils
Requires(postun):   policycoreutils

%description selinux
SELinux policy module for rhc-collector domains. Loaded by the package
scriptlets; does not require the host to be registered.

%prep
%goprep -k
%setup -q -T -D -a1 -n %{name}-%{version}
%autopatch -p1

%if 0%{?fedora}
%generate_buildrequires
# Generate data for the licence check go-vendor-tools provides.
%go_vendor_license_buildrequires -c %{S:2}
%endif

%build
export GO_LDFLAGS="-X github.com/redhatinsights/rhc/pkg/version.Version=%{version}"
%gobuild -o %{gobuilddir}/bin/rhc           %{goipath}/cmd/rhc
%gobuild -o %{gobuilddir}/bin/rhc-server    %{goipath}/cmd/rhc-server
%gobuild -o %{gobuilddir}/bin/rhc-collector %{goipath}/cmd/rhc-collector
%gobuild -o %{gobuilddir}/bin/com.redhat.minimal %{goipath}/cmd/minimal-collector

# Generate man page
%{gobuilddir}/bin/rhc --generate-man-page > rhc.1

# SELinux policy module for the rhc-selinux subpackage (in-tree selinux/).
make -C selinux -f %{_datadir}/selinux/devel/Makefile %{selinux_modulename}.pp
bzip2 -9 selinux/%{selinux_modulename}.pp

%install
install --directory %{buildroot}%{_unitdir}
%if %{with rhcd_compat}
install --directory %{buildroot}%{_sysconfdir}/rhc
%endif
%if 0%{?fedora}
# Only go-vendor-tools are capable of collecting and packaging licenses for our dependencies.
%go_vendor_license_install -c %{S:2}
%endif

# Binaries
install -m 0755 -vd                     %{buildroot}%{_bindir}
install -m 0755 -vp _build/bin/rhc      %{buildroot}%{_bindir}/
install -m 0755 -vd                     %{buildroot}%{_libexecdir}/%{name}
install -m 0755 -vp _build/bin/rhc-server %{buildroot}%{_libexecdir}/%{name}/
install -m 0755 -vp _build/bin/rhc-collector %{buildroot}%{_libexecdir}/%{name}/
# Bash completion
install -m 0755 -vd                     %{buildroot}%{bash_completions_dir}/
install -m 0644 -vp data/completion/rhc.bash  %{buildroot}%{bash_completions_dir}/%{name}
# Collector directories
install -m 0755 -vd                     %{buildroot}%{_prefix}/lib/%{name}/collectors/
install -m 0755 -vd                     %{buildroot}%{_libexecdir}/%{name}/collectors/
# Logrotate
install -m 0755 -vd                     %{buildroot}%{_sysconfdir}/logrotate.d/
install -m 0644 -vp data/logrotate.d/rhc %{buildroot}%{_sysconfdir}/logrotate.d/rhc
# Man page
install -m 0755 -vd                     %{buildroot}%{_mandir}/man1
install -m 0644 -vp rhc.1               %{buildroot}%{_mandir}/man1/rhc.1
# Systemd files
install -m 0755 -vd                     %{buildroot}%{_unitdir}
%if %{with yggdrasil}
install -m 0644 -vp data/systemd/rhc-canonical-facts.*  %{buildroot}%{_unitdir}/
%endif
install -m 0644 -vp data/systemd/rhc-server.service  %{buildroot}%{_unitdir}/
install -m 0644 -vp data/systemd/rhc-server.socket   %{buildroot}%{_unitdir}/
install -m 0644 -vp data/systemd/rhc-collector-com.redhat.minimal.*  %{buildroot}%{_unitdir}/
install -m 0755 -vd %{buildroot}%{_prefix}/lib/systemd/system-preset/
install -m 0644 -vp data/systemd/presets/50-rhc.preset %{buildroot}%{_prefix}/lib/systemd/system-preset/
# Configuration
install -m 0755 -vd                     %{buildroot}%{_sysconfdir}/%{name}/
install -m 0640 -vp data/config/rhc.conf %{buildroot}%{_sysconfdir}/%{name}/rhc.conf
# Minimal collector
install -m 0755 -vp _build/bin/com.redhat.minimal %{buildroot}%{_libexecdir}/%{name}/collectors/com.redhat.minimal
install -m 0644 -vp data/collectors/com.redhat.minimal.toml %{buildroot}%{_prefix}/lib/%{name}/collectors/
# tmpfiles.d
install -m 0755 -vd                     %{buildroot}%{_tmpfilesdir}
install -m 0644 -vp data/tmpfiles.d/rhc.conf %{buildroot}%{_tmpfilesdir}/rhc.conf

%if %{with rhcd_compat}
install -m 0755 -vd %{buildroot}%{_unitdir}/yggdrasil.service.d/
install -m 0644 -vp data/systemd/rhcd.conf %{buildroot}%{_unitdir}/yggdrasil.service.d/
%endif

# SELinux policy module and exported interfaces
install -D -p -m 0644 selinux/%{selinux_modulename}.pp.bz2 %{buildroot}%{_datadir}/selinux/packages/%{selinuxtype}/%{selinux_modulename}.pp.bz2
install -D -p -m 0644 selinux/%{selinux_modulename}.if %{buildroot}%{_datadir}/selinux/devel/include/distributed/%{selinux_modulename}.if


%if %{with check}
%check
%gocheck
%if 0%{?fedora}
# Only go-vendor-tools are capable of validating the generated license string matches rpm's License field.
%go_vendor_license_check -c %{S:2}
%endif
%endif

%clean
# Remove the module cache so rpmbuild can remove the build tree.
GOMODCACHE="%{gobuilddir}/pkg/mod" go clean -modcache
rm -rf %{buildroot}

%pre
%if %{with rhcd_compat}
if [ $1 -eq 2 ] && [ -f /etc/rhc/config.toml ] && [ ! -f /etc/yggdrasil/config.toml ]; then
    cp /etc/rhc/config.toml /etc/yggdrasil/config.toml.migrated
fi
%endif

%post
%if %{with yggdrasil}
%systemd_post rhc-canonical-facts.timer
%endif
%systemd_post rhc-collector-com.redhat.minimal.timer
%tmpfiles_create rhc.conf

%if %{with rhcd_compat}
# rhcd_t is the SELinux type used by the old rhcd daemon. Add it to the
# permissive list so existing policies do not block yggdrasil on upgrade.
# Honor store-root from semanage.conf: image-mode (bootc) uses /etc/selinux
# because /var/lib/selinux is absent at build time (RHEL-259013). Skip when
# no store exists so container installs stay silent (RHEL-138412).
store_root=/var/lib/selinux
if [ -f /etc/selinux/semanage.conf ]; then
    configured=$(sed -n 's/^[[:space:]]*store-root[[:space:]]*=[[:space:]]*\([^[:space:]#]*\).*/\1/p' /etc/selinux/semanage.conf | tail -1)
    [ -n "$configured" ] && store_root=$configured
fi
if [ -d "$store_root/targeted/active" ]; then
    if [ -d /run/systemd/system ]; then
        /usr/sbin/semanage permissive --add rhcd_t || true
    else
        /usr/sbin/semanage permissive --noreload --add rhcd_t || true
    fi
fi
%if %{with yggdrasil}
if [ $1 -eq 1 ]; then
    if [ -d /run/systemd/system ]; then
        systemctl daemon-reload
        systemctl start rhc-canonical-facts.timer
    fi
fi
%endif
if [ $1 -eq 2 ] && [ -f /etc/yggdrasil/config.toml.migrated ]; then
    sed -E 's#^broker( ?=)#server\1#' /etc/yggdrasil/config.toml.migrated > /etc/yggdrasil/config.toml
    echo 'facts-file = "/var/lib/yggdrasil/canonical-facts.json"' >> /etc/yggdrasil/config.toml
    rm /etc/yggdrasil/config.toml.migrated
fi
%endif

%preun
%if %{with yggdrasil}
%systemd_preun rhc-canonical-facts.timer
%endif
%systemd_preun rhc-collector-com.redhat.minimal.timer

%postun
%if %{with yggdrasil}
%systemd_postun_with_restart rhc-canonical-facts.timer
%endif
%systemd_postun_with_restart rhc-collector-com.redhat.minimal.timer

%if %{with rhcd_compat}
if [ $1 -eq 0 ]; then
    if [ -d /run/systemd/system ]; then
        systemctl daemon-reload
    fi
    store_root=/var/lib/selinux
    if [ -f /etc/selinux/semanage.conf ]; then
        configured=$(sed -n 's/^[[:space:]]*store-root[[:space:]]*=[[:space:]]*\([^[:space:]#]*\).*/\1/p' /etc/selinux/semanage.conf | tail -1)
        [ -n "$configured" ] && store_root=$configured
    fi
    if [ -d "$store_root/targeted/active" ]; then
        if [ -d /run/systemd/system ]; then
            /usr/sbin/semanage permissive --delete rhcd_t || true
        else
            /usr/sbin/semanage permissive --noreload --delete rhcd_t || true
        fi
    fi
fi
%endif

%post server
%systemd_post rhc-server.socket

# Runtime activation: start if enabled-but-not-active
if [ -d /run/systemd/system ] \
   && systemctl is-enabled rhc-server.socket >/dev/null 2>&1 \
   && ! systemctl is-active rhc-server.socket >/dev/null 2>&1; then
    systemctl start rhc-server.socket >/dev/null 2>&1 || true
fi

%preun server
%systemd_preun rhc-server.socket rhc-server.service

%postun server
%systemd_postun_with_restart rhc-server.service
%systemd_postun_with_restart rhc-server.socket

%pre selinux
%selinux_relabel_pre -s %{selinuxtype}

%post selinux
%selinux_modules_install -s %{selinuxtype} %{_datadir}/selinux/packages/%{selinuxtype}/%{selinux_modulename}.pp.bz2
%selinux_relabel_post -s %{selinuxtype}

%postun selinux
if [ $1 -eq 0 ]; then
    %selinux_modules_uninstall -s %{selinuxtype} %{selinux_modulename}
    %selinux_relabel_post -s %{selinuxtype}
fi

%if 0%{?fedora}
# With go-vendor-tools, we also get a list of dependency licenses.
%global extra_files -f %{go_vendor_license_filelist}
%else
%global extra_files %{nil}
%endif

%files %{extra_files}
%license LICENSE
%doc CONTRIBUTING.md README.md
# Binaries
%{_bindir}/rhc
%{_libexecdir}/%{name}/rhc-collector
# Bash completion
%{bash_completions_dir}/%{name}
# Man page
%{_mandir}/man1/*
# Systemd
%if %{with yggdrasil}
%{_unitdir}/rhc-canonical-facts.*
%endif
%{_unitdir}/rhc-collector-com.redhat.minimal.*
# Configuration
%attr(0755,root,root) %dir %{_sysconfdir}/%{name}/
%config(noreplace) %attr(0640,root,root) %{_sysconfdir}/%{name}/rhc.conf
# Package data directory
%dir %{_prefix}/lib/%{name}/
# Collector directories
%dir %{_prefix}/lib/%{name}/collectors/
%dir %{_libexecdir}/%{name}/collectors/
# Minimal collector files
%{_libexecdir}/%{name}/collectors/com.redhat.minimal
%{_prefix}/lib/%{name}/collectors/com.redhat.minimal.toml
# Logs
%ghost %attr(0755,root,root) %dir %{_localstatedir}/log/%{name}/
# Logrotate
%config(noreplace) %{_sysconfdir}/logrotate.d/rhc
# Runtime directories
%ghost %attr(0755,root,root) %dir /run/%{name}
# Systemd-tmpfiles configuration file
%{_tmpfilesdir}/rhc.conf

%if %{with rhcd_compat}
%{_unitdir}/yggdrasil.service.d/rhcd.conf
%endif

%files server
%dir %{_libexecdir}/%{name}
%{_libexecdir}/%{name}/rhc-server
%{_unitdir}/rhc-server.service
%{_unitdir}/rhc-server.socket
%{_prefix}/lib/systemd/system-preset/50-rhc.preset

%files selinux
%{_datadir}/selinux/packages/%{selinuxtype}/%{selinux_modulename}.pp.*
%{_datadir}/selinux/devel/include/distributed/%{selinux_modulename}.if
%ghost %verify(not md5 size mode mtime) %{_sharedstatedir}/selinux/%{selinuxtype}/active/modules/200/%{selinux_modulename}

%changelog
%autochangelog
